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
5. **预期离线窗 + 归因分离（老大 2026-09-26 拍板）**：
   - 读 `~/.dsh/timer-agent/expected-offline-window.json`：只有 `windows`（**显式声明**）才抑制告警；
     `observations` 只是画像（**观测值、非承诺**）；单窗 > `declaredCapMinutes`（180 分钟）**一律计异常**。
   - GAP 行改为 `GAP: 离线过 N 分钟（上次 tick …）| NET=… | SERVICE=… | EXPECTED=… | CAUSE=…`，
     **不再一律写「机器/网络离线」** —— 09-26 实测那次是**宿主 ticker 停机**（机器醒着、网 UP、
     员工同窗照常落盘）；旧措辞会把真因带偏，并被员工空闲口径当「宿主离线」扣除。
   - 🔻 **停顿与离线分家（老大 2026-10-08 拍板 · 写侧降噪）**：上面那条「会被当宿主离线扣除」的
     隐患当日被三方同时命中（读侧 CB-Worker 修 `idle_clock.py` 的 `GAP_RE`、写侧 Claude R520 取证
     `recovery_watch.log:103`、DSH 追加统计"当日 GAP 2 条、2/2 都是 NET/SERVICE 皆 UP"）⇒ 定案：
     **`NET=UP 且 SERVICE=UP 且不在已声明窗内` ⇒ 写 `STALL: 宿主 tick 停顿 N 分钟（上次 tick …）`**；
     **其余（`NET=DOWN` 或落在已声明窗内）才写 `GAP: 离线过 …`**（该行格式**与旧版逐字相同**，
     既有读端零影响）。
     理由：两个生产读端都**只该认真离线** —— `scripts/timer_health_check.py:143` 的 `RE_GAP_LINE`
     用 GAP 行解释任务错过、`02-Agents/cb-worker/idle_clock.py` 的 `GAP_RE` 用 GAP 行做空闲扣减；
     停顿混进 GAP ⇒ 「宿主停机」被当成「离线」。**`STALL:` 行不参与离线扣减**（拍板原文见
     `00-Inbox/References/2026-10-08-收尾待办-降噪生效与AOCI与GAP口径.md` §3）。

日志仍写 `logs\\recovery_watch.log`（**保持原格式**，转移行前缀不变，新加 `| GAP:` 行）；
`E:\\`… 无。用法：
  `<backend venv>\\python.exe -X utf8 scripts\\dsh_offline_alert.py`            # 定时任务口径
  `… --test`                                                                    # 演练：只打印，不推送、不写盘
  `… --test --state-file <path> --log-file <path> --simulate-gap-min 40`        # 演练 gap 分支
退出码：0 正常；2 推送失败（供台账识别）。
"""
import argparse
import datetime as dt
import json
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
# 预期离线窗台账（老大 2026-09-26 拍板：观测值非承诺 + 硬上限 ≤3h + 重启不重放）
CONFIG = Path.home() / ".dsh" / "timer-agent" / "expected-offline-window.json"


def expected_window_state(gap_start, gap_end, gap_min):
    """读 DSH 声明的**预期离线窗**，判定本次 gap 是否被声明覆盖。

    语义（2026-09-26 拍板）：
      - 只有 `windows`（**显式声明**）才抑制告警；`observations` 只是画像记录，**不抑制**。
      - 单个已声明窗 > `declaredCapMinutes`（180 分钟）⇒ 一律计异常（防「真故障被吞进预期离线」）。
      - 读不到 / 解析失败 ⇒ **fail-open 到报警侧**（宁可多报，不吞故障）。
    """
    out = {"expected": False, "window": "-", "note": "-", "cap": 180,
           "cause": "未声明（无声明窗或未覆盖本窗）"}
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        out["cause"] = "声明台账不可读（%s）⇒ 不抑制" % type(exc).__name__
        return out
    try:
        cap = int((cfg.get("policy") or {}).get("declaredCapMinutes") or 180)
    except (TypeError, ValueError):
        cap = 180
    out["cap"] = cap
    if gap_min > cap:
        out["cause"] = "超预期上限（%.1f > %d 分钟）" % (gap_min, cap)
        return out
    for w in cfg.get("windows") or []:
        try:
            ws = dt.datetime.fromisoformat(str(w["start"]))
            we = dt.datetime.fromisoformat(str(w["end"]))
        except (KeyError, ValueError):
            continue
        # 🔴 2026-09-28 修复（DSH 亲验）：台账写**带 tz 偏移**的时间戳（如 `2026-09-28T18:08:07+08:00`）
        # 时 `fromisoformat` 产 **aware** 对象，而 `gap_start`/`gap_end` 来自 state 文件 mtime、
        # 是 **naive** 本地时间 ⇒ 下一行比较抛 `TypeError: can't compare offset-naive and
        # offset-aware datetimes`。该分支**只在「存在已声明窗」时才走到** ⇒ 哨兵恰恰在它
        # **唯一存在理由**的那条路（离线恢复上报）上静默崩溃（实测 2026-09-28 19:08 起每 10 分钟
        # `exit 1`、无日志行、无推送；`--test` 同样崩）。此处统一归一到 **naive 本地时间**。
        if ws.tzinfo is not None:
            ws = ws.astimezone().replace(tzinfo=None)
        if we.tzinfo is not None:
            we = we.astimezone().replace(tzinfo=None)
        if ws <= gap_start and gap_end <= we + dt.timedelta(minutes=5):
            out.update({"expected": True,
                        "window": "%s ~ %s" % (w["start"], w["end"]),
                        "note": str(w.get("reason") or "已声明"),
                        "cause": str(w.get("reason") or "已声明")})
            return out
    return out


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
        # 🔴 2026-09-28 fail-open 防御（本单 §三.2）：GAP 分支在 `L181` 崩溃时，崩溃点位于
        # 状态行/`state` 落盘/推送**之前** ⇒ `.net_state` 永不更新 ⇒ 下一 tick 的 gap 只增不减
        # ⇒ **每 10 分钟必崩、不自愈**（实测 09-28 19:08:42→20:20:20 连 8 条 `exit 1`）。
        # 口径与本脚本 `L57` 一致：**归因不可用 ⇒ fail-open 到报警侧**，只记一行、不阻断
        # `net/prev` 状态比较、`state` 落盘与告警推送。
        try:
            exp = expected_window_state(gap_start, dt.datetime.now(), gap_min)
        except Exception as exc:  # noqa: BLE001
            exp = {"expected": False, "window": "-", "note": "-", "cap": 180,
                   "cause": "归因不可用（%s）" % type(exc).__name__}
        # 归因措辞修正（2026-09-26）：旧文案一律写「机器/网络离线」，会把**宿主 ticker 停机**
        # 误记成断网（样本：09-26 09:09→11:19 机器醒着、网 UP、员工同窗仍在落盘）。
        # 判据：恢复后 NET/SERVICE 都正常 ⇒ 不能据此断言断网。
        # 🔻 2026-10-08 拍板：**停顿与离线分家**。
        # 判据：NET=UP 且 SERVICE=UP 且**不在已声明窗内** ⇒ 这是**宿主 tick 停顿**（本哨兵没跑，
        # 但网络与服务都正常）⇒ 写 `STALL:`；其余（NET=DOWN 或落在已声明窗内）才写 `GAP:`
        # （该行格式与旧版**逐字相同**，`timer_health_check.py` / `idle_clock.py` 两个读端零影响）。
        is_stall = (net == "UP" and bool(srv) and not exp["expected"])
        if is_stall:
            lines.append("%s | STALL: 宿主 tick 停顿 %.1f 分钟（上次 tick %s）| NET=UP | SERVICE=UP | EXPECTED=no | CAUSE=%s"
                         % (now_str(), gap_min, st, exp["cause"]))
        else:
            lines.append("%s | GAP: 离线过 %.1f 分钟（上次 tick %s）| NET=%s | SERVICE=%s | EXPECTED=%s | CAUSE=%s"
                         % (now_str(), gap_min, st, net if net else "量具异常",
                            "UP" if srv else "DOWN", "yes" if exp["expected"] else "no", exp["cause"]))
        if exp["expected"]:
            lines.append("%s | GAP(预期已声明): %s｜%s｜上限 %d 分钟未超 ⇒ 按拍板**不推送**"
                         % (now_str(), exp["window"], exp["note"], exp["cap"]))
        elif is_stall:
            body = ("本哨兵**约 %.1f 分钟没跑**（上次探测 %s → 本次 %s），但**网络与服务都正常** ⇒ "
                    "**不是断网**。\n期间夜间任务（%s）**可能整段未跑**，"
                    "建议核对 `logs\\scoreboard_failsafe.log` / 备份目录 / `timer_health`。\n"
                    "归因：EXPECTED=no｜CAUSE=%s\n"
                    % (gap_min, st, now_str(), NIGHT_JOBS, exp["cause"]))
            body += ("本行按 2026-10-08 拍板写 `STALL:` 而非 `GAP:` ⇒ **不参与空闲口径的离线扣减**"
                     "（判据：`NET=UP 且 SERVICE=UP 且不在已声明窗内`）。\n"
                     "常见真因：**宿主 ticker 停机**（判据：`jobs.json` 该窗执行记录是否为 `0` 条）"
                     "或**机器休眠**（判据：`Get-WinEvent -LogName System` 的睡眠/恢复事件）"
                     "—— 见 `stock-tool-recovery` 手册。")
            alerts.append(("⚠️ 恢复即报：宿主 tick 停顿过 %.1f 分钟" % gap_min, body))
        else:
            body = ("离线约 **%.1f 分钟**（上次探测 %s → 本次 %s）。\n"
                    "期间本哨兵根本没在跑 ⇒ 夜间任务（%s）**可能整段未跑**，"
                    "建议核对 `logs\\scoreboard_failsafe.log` / 备份目录 / `timer_health`。\n"
                    "归因：EXPECTED=%s｜CAUSE=%s\n"
                    % (gap_min, st, now_str(), NIGHT_JOBS,
                       "yes" if exp["expected"] else "no", exp["cause"]))
            if net == "UP" and srv:
                body += ("⚠ 恢复后 **NET=UP 且 SERVICE=UP** ⇒ **不能据此断言「断网」**。"
                         "常见真因是**宿主 ticker 停机**（判据：`jobs.json` 该窗执行记录是否为 `0` 条）"
                         "或**机器休眠**（判据：`Get-WinEvent -LogName System` 的睡眠/恢复事件）"
                         "—— 见 `stock-tool-recovery` 手册与 `knowledge/troubleshooting/2026-09-04-network-outage-scheduler-stall.md`。")
            alerts.append(("⚠️ 恢复即报：离线过 %s" % exp["cause"], body))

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
