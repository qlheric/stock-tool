"""秒级预警 · 13:00 盘中验收前置亲验（只读 + 不推送）。

亲验点：白名单 5 只在**当前实时价**下，check_realtime_alerts 的判定是否正确。
push=False ⇒ 不发推送，安全。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text

from app.core.database import SessionLocal, engine
from app.services.realtime_alert_service import build_watchlist, check_realtime_alerts

db = SessionLocal()
wl = build_watchlist(db)
print("=== 白名单 ===")
for c in wl["codes"]:
    print(f"  {c:12s} 止损={wl['stops'].get(c)}  来源={wl['sources'].get(c)}")

print("\n=== 当前实时价 vs 止损（亲验判据）===")
try:
    from app.collectors.tencent_quote_adapter import fetch_realtime_quotes  # type: ignore
    q = fetch_realtime_quotes(wl["codes"])
    for c in wl["codes"]:
        px = (q or {}).get(c)
        px = px.get("price") if isinstance(px, dict) else px
        stop = wl["stops"].get(c)
        if px is None:
            print(f"  {c:12s} 实时价取不到")
        else:
            hit = "🔴 跌破止损" if float(px) <= float(stop) else "ok"
            print(f"  {c:12s} 实时={px}  止损={stop}  → {hit}")
except Exception as e:  # noqa: BLE001
    print("  ⚠️ 直接取价失败（换用服务内部实现）：", type(e).__name__, e)

print("\n=== 实调 check_realtime_alerts(push=False) ===")
r = check_realtime_alerts(push=False, db=db)
print(f"  checked={r.get('checked')}  triggered={r.get('triggered')}  written={r.get('written')}  note={r.get('note')}")
for h in (r.get("hits") or [])[:8]:
    print("   hit:", h)

print("\n=== AlertRecord 表今日记录 ===")
try:
    with engine.connect() as c:
        cols = [x[1] for x in c.execute(text("PRAGMA table_info(alert_record)"))]
        print("  列:", cols)
        n = c.execute(text("SELECT COUNT(*) FROM alert_record")).scalar()
        print("  总行数:", n)
        for row in c.execute(text("SELECT * FROM alert_record ORDER BY id DESC LIMIT 5")):
            print("   ", row)
except Exception as e:  # noqa: BLE001
    print("  查询失败:", type(e).__name__, e)
