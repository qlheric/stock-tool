"""模拟盘 ORM 模型：跟踪策略信号模拟交易。"""
from sqlalchemy import Column, Float, Integer, String

from app.core.database import Base


class SimPosition(Base):
    """模拟持仓（单股单仓）。"""

    __tablename__ = "sim_position"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(8), nullable=False)
    name = Column(String(32), default="")
    strategy = Column(String(32), default="manual")  # 来源策略
    buy_date = Column(String(10), nullable=False)
    buy_price = Column(Float, nullable=False)
    qty = Column(Float, default=100)  # 股数
    status = Column(String(8), default="open")  # open/closed
    sell_date = Column(String(10), default="")
    sell_price = Column(Float)
    pnl_pct = Column(Float)  # 已实现收益率 %
    stop_price = Column(Float)  # 止损价


class SimTrade(Base):
    """模拟交易流水。"""

    __tablename__ = "sim_trade"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(8), nullable=False)
    name = Column(String(32), default="")
    strategy = Column(String(32), default="manual")
    action = Column(String(8), nullable=False)  # buy/sell
    price = Column(Float, nullable=False)
    qty = Column(Float)
    trade_date = Column(String(10), nullable=False)
    reason = Column(String(50), default="")
