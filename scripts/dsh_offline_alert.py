# -*- coding: utf-8 -*-
"""断网 / 离线预警哨兵（每 10 分钟 · 纯本地判定 · 不耗 AI 额度）—— 老大 2026-09-14 18:4x 拍板
「夜间不一定什么时候断网，留一个断网预警就行」。

取代 `recovery_watch.ps1`（原版**只写日志、不告警**，且探针未绕代理）。本脚本做四件事：

1. **双判据探网（全部裸 socket 直连，不经 urllib/系统代理）** —— 见 §18.10 的教训
   （09-14 夜哨 502 误报根因 = 环境变量代理劫持）；
   两个独立主机 `qt.gtimg.cn:443` / `www.baidu.com:443`：都通=UP、都不通=DOWN、
   **不一致=「量具异常」（只记不报、不改状态）**。
2. **服务探活**：裸 socket 发 `GET /api/v1/health`，看状态行是否 200（端口可达 ≠ app 在答）。
3. **转移即报**：NET UP→DOWN 「⚠️ 断网（起）」；DOWN→UP 「✅ 网络恢复（含时长）」；服务不可达也会报。
4. **恢复即报（治"机器睡着了"）**：本脚本每 10 分钟跑一次，用 `.net_state` 的 mtime 当"上次 tick"；
   若发现 gap > 25 分钟 ⇒ 说明**机器/网络刚离线过一段**（睡眠/断电/长断网期间本脚本根本没跑）
   ⇒ 恢复后**第一条就报**：离线时长 + 期间**可能整段丢的夜间任务**。
   点此治的病：夜间 03:00 清理 / 03:30 备份 / 03:45 WAL 因机器入睡整段未跑，而表象是"断网"，
   09-14 我们为此查错方向查了一整天。

日志仍写 `logs\\recovery_watch.log`（**保持原格式**，转移行前缀不变，新加 `| GAP:` 行）；
`E:\\`… 无。用法：
  `<backend venv>\\python.exe -X utf8 scripts\\dsh_offline_alert.py`            # 定时任务口径
  `… --test`                                                                    # 演练：只打印，不推送、不写盘
  `… --test --state-file <path> --log-file <path> --simulate-gap-min 40`        # 演练 gap 分支
退出码：0 正常；2 推送失败（供台账识别）。
"""
import argparse
import datetime as dt
import socket
import sys
from pathlib import Path

ROOT = Path(r"G:\workagent1\stock-tool")
sys.path.insert(0, str(ROOT / "backend"))

LOGS = ROOT / "logs"
STATE = LOGS / ".net_state"
LOG = LOGS / "recovery_watch.log"
GAP_MIN = 25  # > 该值视为「刚离线过一段」（脚本每 10 分钟一次 ⇒ 2.5 倍间隔）
NIGHT_JOBS = "03:00 清理 / 03:30 备份 / 03:45 WAL 收缩 / 夜间哨兵"


def tcp_ok(host, port, timeout=5):
    """裸 socket 建连（不经任何代理；**强制 IPv4** —— IPv6 地址不可路由时会让判定假 DOWN）。"""
    try:
        ip = socket.gethostbyname(host)  # IPv4 解析（失败即算不通）
    except OSError:
        return False
    try:
        with socket.create_connection((ip, port), timeout=timeout) as s:
            s.settimeout(timeout)
            try:
                s.sendall(b"GET / HTTP/1.0\r\nHost: %s\r\n\r\n" % host.encode())
                s.recv(64)
            except OSError:
                pass
            return True  # 连上了就算通（是否回内容不影响"网络可达"判定）
    except OSError:
        return False


def http_ok(host, port, path, timeout=5):
    """裸 socket 手写 HTTP（本地服务探活：端口可达 ≠ app 在答）。"""
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(("GET %s HTTP/1.0\r\nHost: %s\r\n\r\n" % (path, host)).encode())
            head = s.recv(128).decode("latin-1", "replace")
            return " 200" in head.splitlines()[0] if head else False
    except OSError:
        return False


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="演练：只打印，不推送、不写盘")
    ap.add_argument("--state-file", default=str(STATE))
    ap.add_argument("--log-file", default=str(LOG))
    ap.add_argument("--simulate-gap-min", type=float, default=None, help="演练：伪造上次 tick 距今 N 分钟")
    args = ap.parse_args()
    state = Path(args.state_file)
    log = Path(args.log_file)

    a = tcp_ok("qt.gtimg.cn", 443)
    b = tcp_ok("www.baidu.com", 443)
    srv = http_ok("127.0.0.1", 8765, "/api/v1/health")
    if a and b:
        net = "UP"
    elif not a and not b:
        net = "DOWN"
    else:
        net = None  # 量具异常：两判据不一致

    prev = "UP"
    try:
        # 防御：旧哨兵用 PS5.1 `Set-Content -Encoding utf8` 写状态，可能带 BOM/CRLF ⇒ 必须剥掉，
        # 否则 `net != prev` 恒真 ⇒ 断网预警会刷屏（本脚本自己写的是无 BOM 的纯文本）。
        prev = state.read_text(encoding="utf-8", errors="replace").strip().lstrip("\ufeff") or "UP"
    except OSError:
        pass
    try:
        last_tick = state.stat().st_mtime
    except OSError:
        last_tick = None
    gap_min = args.simulate_gap_min if args.simulate_gap_min is not None else (
        (dt.datetime.now().timestamp() - last_tick) / 60.0 if last_tick else 0.0)
    gap_start = (dt.datetime.now() - dt.timedelta(minutes=gap_min)) if args.simulate_gap_min is not None else (
        dt.datetime.fromtimestamp(last_tick) if last_tick else dt.datetime.now())

    print("[offline_alert] net_a=%s net_b=%s -> net=%s | srv=%s | prev=%s | gap=%.1f min"
          % (a, b, net if net else "量具异常", "UP" if srv else "DOWN", prev, gap_min))

    alerts, lines = [], []
    if net is None:
        lines.append("%s | 量具异常：两判据不一致（a=%s b=%s）| SERVICE: %s"
                     % (now_str(), a, b, "UP" if srv else "DOWN"))
    elif net != prev:
        lines.append("%s | NET: %s -> %s | SERVICE: %s" % (now_str(), prev, net, "UP" if srv else "DOWN"))
        if net == "DOWN":
            alerts.append(("⚠️ 断网（起）", "网络不可达（两判据一致：qt.gtimg.cn / www.baidu.com 均失败）。\n"
                                           "服务侧：%s\n后续每次探测都会记录；恢复时我会再报一次（含时长）。"
                          % ("UP" if srv else "DOWN")))
        else:
            alerts.append(("✅ 网络恢复", "网络已恢复（%s → UP）。\n服务侧：%s"
                           % (prev, "UP" if srv else "DOWN")))
    if not srv and net != "DOWN":
        alerts.append(("⚠️ 服务不可达（8765）", "本地 `GET /api/v1/health` 未返回 200，但网络正常 ⇒ 疑似服务侧问题（非断网）。"))

    if gap_min > GAP_MIN:
        st = gap_start.strftime("%Y-%m-%d %H:%M:%S")
        lines.append("%s | GAP: 机器/网络离线过 %.1f 分钟（上次 tick %s）| SERVICE: %s"
                     % (now_str(), gap_min, st, "UP" if srv else "DOWN"))
        alerts.append(("⚠️ 恢复即报：机器/网络离线过",
                       "离线约 **%.1f 分钟**（上次探测 %s → 本次 %s）。\n"
                       "期间本哨兵根本没在跑（睡眠/断电/长断网）⇒ 夜间任务（%s）**可能整段未跑**，"
                       "建议核对 `logs\\scoreboard_failsafe.log` / 备份目录 / `timer_health`。"
                       % (gap_min, st, now_str(), NIGHT_JOBS)))

    if args.test:
        print("---- 演练模式：不推送、不写盘 ----")
        for ln in lines:
            print("  [将写日志]", ln)
        for title, body in alerts:
            print("  [将推送] %s\n%s" % (title, body))
        if not (lines or alerts):
            print("  （无变化、无 gap ⇒ 本次无事，符合预期）")
        return 0

    rc = 0
    if lines:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8", errors="replace") as f:
            for ln in lines:
                f.write(ln + "\n")
    if net:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(net, encoding="utf-8")
    for title, body in alerts:
        try:
            from app.services.push_service import push_message

            print("[offline_alert] push+ %s -> %s" % (title, push_message(title, body)))
        except Exception as exc:  # noqa: BLE001
            print("[offline_alert] 推送失败: %s" % exc)
            rc = 2
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
