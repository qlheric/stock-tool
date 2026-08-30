"""股指期货与国际市场 ORM 模型。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class FuturesDaily(Base):
    """股指期货主连行情（新浪 futures_main_sina，日度）。

    注：前20席位持仓数据源（新浪）当前返回空，暂以主连持仓量+基差作为机构态度代理。
    """

    __tablename__ = "futures_daily"
    __table_args__ = (
        UniqueConstraint("fut_code", "trade_date", name="uq_futures_daily_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    fut_code = Column(String(8), nullable=False)  # IF0/IC0/IH0/IM0
    trade_date = Column(String(10), nullable=False)
    open = Column(Float)
    high = Column(Float)
    low = Column(Float)
    close = Column(Float)
    settle = Column(Float)  # 结算价
    volume = Column(Float)  # 成交量（手）
    open_interest = Column(Float)  # 持仓量（手）
    basis = Column(Float)  # 基差 = 期货结算 - 现货收盘（沪深300等对应指数）
    premium_rate = Column(Float)  # 升贴水率 %


class MarketDaily(Base):
    """国际市场日度数据（美股指数/汇率/全球指数）。"""

    __tablename__ = "market_daily"
    __table_args__ = (
        UniqueConstraint("item_code", "trade_date", name="uq_market_daily_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_code = Column(String(16), nullable=False, index=True)  # sp500/nasdaq/dow/usd_cnh/...
    item_name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False)
    close = Column(Float)
    pct_chg = Column(Float)
