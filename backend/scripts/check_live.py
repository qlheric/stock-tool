import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
from app.core.database import SessionLocal
from app.models.enhance import StockNews, FinancialMetric
from sqlalchemy import select, func

db = SessionLocal()
n_news = db.execute(select(func.count(func.distinct(StockNews.ts_code)))).scalar()
n_fin = db.execute(select(func.count(func.distinct(FinancialMetric.ts_code)))).scalar()
n_gm = db.execute(select(func.count(func.distinct(FinancialMetric.ts_code))).where(FinancialMetric.gross_margin.isnot(None))).scalar()
print(f"新闻覆盖: {n_news} 只")
print(f"财务覆盖: {n_fin} 只")
print(f"有毛利率: {n_gm} 只")
db.close()
