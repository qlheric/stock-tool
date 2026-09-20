# -*- coding: utf-8 -*-
r"""夜间值守哨兵（2026-08-29）：每 10 分钟检查 stock-tool 健康接口，
连续 3 次失败（约 15 分钟）→ 通过微信 Bot 告警用户；恢复正常后也告知。
watchdog 负责自愈，本哨兵负责"自愈失败时的最后一道通知"。

用法：backend\.venv\Scripts\python.exe -X utf8 scripts\night_watch.py

2026-09-14：健康检查改为**双判据并联**（HTTP 不走代理 + 裸 socket），
原因见 `http_health` 注释里的 502 误报事故。
"""
import json
import socket
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(r"G:\workagent1\stock-tool")
sys.path.insert(0, str(ROOT / "backend"))

HEALTH_URL = "http://127.0.0.1:8765/api/v1/health"
HEALTH_HOST = "127.0.0.1"
HEALTH_PORT = 8765
CHECK_SECONDS = 600  # 10 分钟一次
FAIL_THRESHOLD = 3    # 连续 3 次失败 → 告警（约 15 分钟）
LOG = ROOT / "logs" / "night_watch.log"

# 强制不走代理的 opener —— 2026-09-14 本地健康检查被代理劫持过一次，见 http_health 注释
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} [night_watch] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def http_health() -> tuple[bool, str]:
    """判据①：HTTP 健康接口，**强制不走任何代理**。

    🔴 2026-09-14 事故（本函数存在的理由）：
    07:10:57 / 07:20:58 / 07:30:58 / 07:41:03 夜哨连续报 `HTTP Error 502: Bad Gateway`，
    07:31 经 push+ 误报了老大；而**同期 watchdog.log 里 app 心跳 07:10~07:40 全绿**、
    三种手工探测均 200 ⇒ 服务其实一直健康。
    **已复现根因**：给 urllib 设 `http_proxy=http://127.0.0.1:7897`（Clash Verge 混合端口）后，
    打 127.0.0.1:8765 **三个主机名全部 `502 Bad Gateway`**；不设则全部 200。
    排除项：①Clash 自身日志写明 `System proxy is disabled.`（系统代理全程关闭）
    ②实测 `ProxyEnable=1` 时 `proxy_bypass_registry('127.0.0.1') = True` ⇒ 注册表代理会自动绕过回环。
    ⇒ **唯一能造成 502 的路径 = 环境变量代理**（env 代理只由 `no_proxy` 决定，而本机 `no_proxy` 为空）。
    ⇒ 修法：本地健康检查**构造上不碰代理**。
    """
    try:
        with _NO_PROXY_OPENER.open(HEALTH_URL, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("data", {}).get("status") == "ok":
                return True, "ok"
            return False, f"status 非 ok: {data}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def raw_http_health() -> tuple[bool, str]:
    """判据②：**裸 socket 手写 HTTP 请求** —— 绕过 urllib，构造上不可能被代理解释。

    与判据①并联使用：两者结论不一致 ⇒ **是某个量具坏了，不是服务挂了**（§19.14 同族）。
    注意这里**不是**只连端口：只连端口无法区分「app 卡死但内核仍在 accept」，
    而手写 HTTP 能真正验证 app 是否在应答（那是 09-11 卡死事故的形态）。
    """
    try:
        with socket.create_connection((HEALTH_HOST, HEALTH_PORT), timeout=5) as s:
            s.sendall(b"GET /api/v1/health HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            buf = b""
            while len(buf) < 65536:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
        head, _, body = buf.decode("utf-8", "replace").partition("\r\n\r\n")
        parts = head.split(" ")
        status = parts[1] if len(parts) >= 2 else "?"
        if status != "200":
            return False, f"HTTP {status}"
        data = json.loads(body)
        if data.get("data", {}).get("status") == "ok":
            return True, "ok"
        return False, f"status 非 ok: {data}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def check_health() -> bool:
    """两道独立判据并联：**都失败**才算服务真挂（防单个量具故障 → 误报）。"""
    ok1, msg1 = http_health()
    if ok1:
        return True
    ok2, msg2 = raw_http_health()
    if ok2:
        # 🔭 自诊断：2026-09-14 那次误报的「最后一跳」当时没查清（无环境级/注册表代理，
        # 但 env 代理可复现同样的 502）。所以这里把代理真相**当场打出来**，
        # 让下一次发生即是自证事件，不用再事后考古。
        import os

        proxies = urllib.request.getproxies()
        envs = {k: v for k, v in os.environ.items() if "proxy" in k.lower()}
        log(f"⚠️ HTTP 判据失败（{msg1}），但裸 socket 判据正常 ⇒ 判为「量具异常」不计失败"
            f"（典型：请求被代理劫持，见 http_health 注释）")
        log(f"   ↳ 自诊断: getproxies()={proxies} | 环境代理变量={envs} | no_proxy={os.environ.get('no_proxy')}")
        return True
    log(f"health check failed: HTTP={msg1} | raw={msg2}")
    return False


def alert_push(text: str) -> None:
    """🔴 2026-09-13 改用 push+（PushPlus）单通道 —— 老大令「放弃掉微信端」。

    弃用原因（实测）：dsh-weixin Bot（ilink）在本哨兵侧 **6/6 全部 Bot=False、
    从未成功送达过一次**；而 PushPlus 一直正常（用户实际收到的就是它）。
    """
    try:
        from app.services.push_service import push_message

        res = push_message("夜间值守告警", text)
        ok = bool(res) and any(v for v in res.values() if v is not False)
        log(f"push+ 告警已发出（返回={res}，判定={ok}）: {text[:40]}")
    except Exception as exc:  # noqa: BLE001
        log(f"push+ 告警发送失败: {exc}")


def main() -> None:
    log("夜间值守哨兵启动（每 10 分钟检查；连续 3 次失败经 **push+（PushPlus）** 告警 —— 2026-09-13 弃微信端）")
    fails = 0
    alerted = False
    while True:
        time.sleep(CHECK_SECONDS)
        if check_health():
            if alerted:
                alert_push("✅ stock-tool 服务已恢复正常，夜间值守继续。")
                alerted = False
            fails = 0
        else:
            fails += 1
            log(f"连续失败 {fails}/{FAIL_THRESHOLD}")
            if fails >= FAIL_THRESHOLD and not alerted:
                alert_push(
                    "⚠️ 夜间值守告警：stock-tool 服务连续约 15 分钟健康检查失败，"
                    "watchdog 未能自愈。请检查机器网络/电源。"
                )
                alerted = True


if __name__ == "__main__":
    main()
