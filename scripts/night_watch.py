# -*- coding: utf-8 -*-
"""夜间值守哨兵（2026-08-29）：每 10 分钟检查 stock-tool 健康接口，
连续 3 次失败（约 15 分钟）→ 通过微信 Bot 告警用户；恢复正常后也告知。
watchdog 负责自愈，本哨兵负责"自愈失败时的最后一道通知"。

用法：backend\.venv\Scripts\python.exe -X utf8 scripts\night_watch.py
"""
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(r"G:\workagent1\stock-tool")
sys.path.insert(0, str(ROOT / "backend"))

HEALTH_URL = "http://127.0.0.1:8765/api/v1/health"
CHECK_SECONDS = 600  # 10 分钟一次
FAIL_THRESHOLD = 3    # 连续 3 次失败 → 告警（约 15 分钟）
LOG = ROOT / "logs" / "night_watch.log"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} [night_watch] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def check_health() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("data", {}).get("status") == "ok"
    except Exception as exc:  # noqa: BLE001
        log(f"health check failed: {exc}")
        return False


def alert_weixin(text: str) -> None:
    try:
        from app.services.weixin_service import push_weixin

        ok = push_weixin(text)
        log(f"微信告警已发送（Bot={ok}）: {text[:40]}")
    except Exception as exc:  # noqa: BLE001
        log(f"微信告警发送失败: {exc}")


def main() -> None:
    log("夜间值守哨兵启动（每 10 分钟检查，连续 3 次失败微信告警）")
    fails = 0
    alerted = False
    while True:
        time.sleep(CHECK_SECONDS)
        if check_health():
            if alerted:
                alert_weixin("✅ stock-tool 服务已恢复正常，夜间值守继续。")
                alerted = False
            fails = 0
        else:
            fails += 1
            log(f"连续失败 {fails}/{FAIL_THRESHOLD}")
            if fails >= FAIL_THRESHOLD and not alerted:
                alert_weixin(
                    "⚠️ 夜间值守告警：stock-tool 服务连续约 15 分钟健康检查失败，"
                    "watchdog 未能自愈。请检查机器网络/电源。"
                )
                alerted = True


if __name__ == "__main__":
    main()
