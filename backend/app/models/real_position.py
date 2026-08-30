"""真实持仓 ORM 模型（手动录入，加权成本，实时盈亏，含买卖流水）。

与模拟盘（SimPosition，固定 100 股学习用）不同：
- 数量/成本自定，支持部分卖出、加仓加权成本
- 记录完整买卖流水（含每次卖出盈亏）
- 主页持仓板块数据源（自选上方展示）
"""
from sqlalchemy import Column, Float, Integer, String, Text

from app.core.database import Base


class RealPosition(Base):
    """真实持仓（一只股票一行，open 状态唯一）。"""

    __tablename__ = "real_position"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)  # 600519.SH
    symbol = Column(String(10), nullable=False, index=True)  # 600519
    name = Column(String(30), default="")
    qty = Column(Integer, nullable=False)  # 剩余持仓股数
    avg_cost = Column(Float, nullable=False)  # 加权平均成本
    stop_price = Column(Float)  # 手动止损价（可选）
    note = Column(String(200), default="")  # 建仓备注（买入逻辑）
    status = Column(String(8), default="open")  # open / closed
    updated_at = Column(String(19), default="")
    closed_at = Column(String(19), default="")


class RealTrade(Base):
    """真实买卖流水。"""

    __tablename__ = "real_trade"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    action = Column(String(4), nullable=False)  # buy / sell
    price = Column(Float, nullable=False)  # 成交价
    qty = Column(Integer, nullable=False)  # 股数
    amount = Column(Float, nullable=False)  # 成交金额
    pnl = Column(Float)  # 卖出盈亏（元，仅 sell）
    pnl_pct = Column(Float)  # 卖出盈亏%（仅 sell）
    trade_date = Column(String(10), nullable=False)  # YYYY-MM-DD
    reason = Column(String(200), default="")  # 卖出原因/备注
    created_at = Column(String(19), default="")
