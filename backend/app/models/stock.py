"""股票基础信息 ORM 模型。"""
from sqlalchemy import Column, Float, Integer, String

from app.core.database import Base


class StockBasic(Base):
    __tablename__ = "stock_basic"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), unique=True, nullable=False, index=True)  # 600519.SH
    symbol = Column(String(8), nullable=False)  # 600519
    name = Column(String(32), nullable=False)
    industry = Column(String(32), default="")
    market = Column(String(4), default="")  # 板块：主板/创业板/科创板/北交所（**不是**交易所后缀）
    list_date = Column(String(10), default="")
    total_share = Column(Float, default=0.0)  # 万股
    float_share = Column(Float, default=0.0)  # 万股
    is_active = Column(Integer, default=1)  # 1=正常 0=停牌/退市
