"""断网恢复核查与补拉（不依赖 AI，可由 timer-agent command 任务直接跑）。

场景：2026-09-23 04:5x–08:30 断网（老大预告）。窗口内失败属预期；本脚本在网络恢复后核查 + 补拉。

设计边界（严格）：
  - 只做**诊断** + **news_flash 补拉**（幂等、安全、断网期唯一必然受损的数据）；
  - **不动** K 线/指标/情绪/回填（这些要么另有自动链路，要么需人工判断时机）；
  - 网络仍不通时**不报错退出**，只如实记录（供人看）。
报告：logs/net_recovery_<YYYYMMDD>.log
"""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG = os.path.join(LOG_DIR, f"net_recovery_{datetime.now():%Y%m%d}.log")

_lines: list[str] = []


def say(s: str):
    line = f"[{datetime.now():%H:%M:%S}] {s}"
    print(line, flush=True)
    _lines.append(line)


def check_net() -> bool:
    import urllib.request
    for url, name in (("https://qt.gtimg.cn", "腾讯行情源"), ("https://www.baidu.com", "公网")):
        try:
            urllib.request.urlopen(url, timeout=8)
            say(f"网络 OK：{name}")
            return True
        except Exception as e:  # noqa: BLE001
            say(f"网络 ✗ {name}：{type(e).__name__}")
    return False


def check_service():
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:8765/api/v1/health", timeout=8) as r:
            say(f"服务 health：HTTP {r.status} {r.read().decode()[:120]}")
    except Exception as e:  # noqa: BLE001
        say(f"服务 health ✗：{type(e).__name__}: {e}（若已挂→按手册 §3：kill_service_admin.ps1 + schtasks /run）")
    try:
        import subprocess
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | "
             "Select-Object -ExpandProperty OwningProcess -Unique) -join ','"],
            capture_output=True, text=True, timeout=30)
        say(f"8765 监听进程 pid = {out.stdout.strip() or '（无！服务可能已挂）'}")
    except Exception as e:  # noqa: BLE001
        say(f"进程查询失败：{type(e).__name__}")


def check_watchdog():
    p = os.path.join(LOG_DIR, "watchdog.log")
    if not os.path.exists(p):
        say(f"watchdog.log 不存在：{p}")
        return
    with open(p, encoding="utf-8", errors="replace") as f:
        tail = f.readlines()[-40:]
    say("watchdog.log 尾部（找 missed / misfire / 心跳）：")
    for ln in tail:
        if any(k in ln for k in ("missed", "misfire", "心跳", "STALE", "restart", "ERROR")):
            say("    " + ln.strip()[:160])


def check_data():
    from sqlalchemy import text
    from app.core.database import engine
    today = f"{datetime.now():%Y-%m-%d}"
    with engine.connect() as c:
        n_news = c.execute(text(
            "SELECT COUNT(*) FROM news_flash WHERE substr(publish_time,1,10)=:d"), {"d": today}).scalar()
        say(f"今日快讯 news_flash 条数 = {n_news}   （断网期该 30 分钟任务会失败）")
        n_news_all = c.execute(text("SELECT COUNT(*) FROM news_flash")).scalar()
        last_news = c.execute(text("SELECT MAX(publish_time) FROM news_flash")).scalar()
        say(f"快讯总量 = {n_news_all}，最新 publish_time = {last_news}")
        k = c.execute(text("SELECT MAX(trade_date) FROM kline_daily")).scalar()
        say(f"kline_daily 最新 trade_date = {k}（今日 K 线要等 15:35 posttrade，属正常）")
    return n_news


def refill_news() -> None:
    """断网期唯一必然受损的数据：快讯。幂等，安全。"""
    try:
        from app.services.fetch_news_flash_service import update_news_flash
        n = update_news_flash(limit=200)
        say(f"✅ 快讯补拉完成：{n}")
    except Exception as e:  # noqa: BLE001
        say(f"快讯补拉失败（可重试，幂等）：{type(e).__name__}: {e}")


def main():
    say("=" * 60)
    say("断网恢复核查（DSH 2026-09-23 布；老大预告 04:5x–08:30 断网）")
    net = check_net()
    check_service()
    check_watchdog()
    try:
        check_data()
    except Exception:  # noqa: BLE001
        say("数据核查异常：\n" + traceback.format_exc()[:600])
    if net:
        refill_news()
    else:
        say("⚠️ 网络仍不通 ⇒ 跳过补拉（窗口内失败属预期，下次再跑本脚本即可）")
    say("提醒：本脚本**不动** K线/指标/情绪/回填；若员工轮询因断网停摆，08:30 轮次会自动接手 7 张单。")
    say("=" * 60)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("\n".join(_lines) + "\n")
    print(f"\n报告已追加：{LOG}")


if __name__ == "__main__":
    main()
