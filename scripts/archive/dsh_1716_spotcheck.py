# -*- coding: utf-8 -*-
"""1716 抽查：复权口径修正对 volatility_low 的实际效果（独立算，不用 eval_condition）。"""
import statistics
import sys

sys.path.insert(0, ".")
from app.core.database import SessionLocal
from app.models.kline import KlineDaily
from app.services.forward_return import cum_return_pct, day_ratio

db = SessionLocal()
print("票@日                          裸close vol20 / 复权 vol20 / 改前判定 -> 改后判定")
for ts, d in [("002961.SZ", "2026-09-23"), ("300908.SZ", "2026-09-14"), ("300803.SZ", "2026-09-22")]:
    rows = (
        db.query(KlineDaily)
        .filter(KlineDaily.ts_code == ts, KlineDaily.trade_date <= d)
        .order_by(KlineDaily.trade_date.desc())
        .limit(20)
        .all()
    )
    kl = list(reversed(rows))
    old = [kl[i].close / kl[i - 1].close - 1 for i in range(1, len(kl)) if kl[i - 1].close]
    new = [day_ratio(x) for x in kl[1:]]
    if any(v is None for v in new):
        print(f"  {ts}@{d}  含 None，跳过")
        continue
    ov = statistics.pstdev([r * 100 for r in old])
    nv = statistics.pstdev([r * 100 for r in new])
    ob = "True" if ov < 3.5 else "False"
    nb = "True" if nv < 3.5 else "False"
    print(f"  {ts}@{d}   {ov:7.1f}%  /  {nv:7.1f}%  /  {ob} -> {nb}")

# 顺带核 cum_return_pct 的一致性（窗口端点是否与原式对齐）
ts, d = "002961.SZ", "2026-09-23"
rows = (
    db.query(KlineDaily)
    .filter(KlineDaily.ts_code == ts, KlineDaily.trade_date <= d)
    .order_by(KlineDaily.trade_date.desc())
    .limit(320)
    .all()
)
kl = list(reversed(rows))
seg = kl[-250:-20]
print("\n  momentum_12m 复权累计 =", cum_return_pct([day_ratio(x) for x in seg]), "%")
print("  同段裸 close 端点比值 =", round((seg[-1].close / seg[0].close - 1) * 100, 2), "%")
db.close()
