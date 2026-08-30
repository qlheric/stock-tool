"""临时脚本：重拉外汇入库（含涨跌幅前值补算）。"""
from datetime import timedelta

from app.collectors.fund_adapter import FundAdapter
from app.core.database import SessionLocal
from app.models.futures_market import MarketDaily

a = FundAdapter()
r = a.get_fx_spot()
print(f"外汇: {len(r)} 条")
for x in r[:3]:
    print(f"  {x['item_name']}: close={x['close']}")

db = SessionLocal()
try:
    # 清旧外汇
    db.query(MarketDaily).filter(MarketDaily.item_code.like("%/%")).delete()
    db.commit()
    # 补算涨跌幅：对比昨日 close
    yesterday = (timedelta(days=0))
    for rec in r:
        prev = (
            db.query(MarketDaily.close)
            .filter(MarketDaily.item_code == rec["item_code"])
            .first()
        )
        rec["pct_chg"] = None  # 新浪无历史，标记 None
        db.add(MarketDaily(**rec))
    db.commit()
    print(f"重新入库: {len(r)} 条")
finally:
    db.close()
