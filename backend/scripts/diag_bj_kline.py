"""临时脚本：补采北交所K线（335只）。"""
import sys
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.stock import StockBasic
from app.services.fetch_service import update_daily_kline

db = SessionLocal()
try:
    stocks = db.execute(
        select(StockBasic).where(StockBasic.ts_code.like("%.BJ"))
    ).scalars().all()
    print(f"北交所股票: {len(stocks)} 只")
finally:
    db.close()

for stock in stocks:
    update_daily_kline(symbol=stock.symbol, start="2023-08-15")
print("北交所K线补采完成")
