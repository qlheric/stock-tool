"""A杀反抽战法 · 时机记录模型：每次观察池股票触发"可布局"买点的快照 + 回填涨跌。

用途：独立进化机制的样本库 —— 按触发时的回撤档位/RSI/量比分组统计反抽胜率，
不断优化"进入时机"（选股认证策略不做本质改变）。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ReboundTrigger(Base):
    """A杀反抽时机记录。

    trigger_date: 买点触发日（可布局日）
    close: 触发日收盘（回填基准）
    score: 时机评分
    drawdown: 触发时距最高回撤%
    max_drawdown: 急跌段最大回撤%
    rsi: 触发时 RSI(14)
    volume_ratio: 触发时量比
    pattern: 触发时止跌K线形态
    target_price/stop_price: 风控价位
    pct_1d/3d/5d: 触发后 1/3/5 日涨跌幅（回填）
    """

    __tablename__ = "rebound_trigger"
    __table_args__ = (
        UniqueConstraint("ts_code", "trigger_date", name="uq_rebound_trigger_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    trigger_date = Column(String(10), nullable=False, index=True)
    close = Column(Float)
    score = Column(Float)
    drawdown = Column(Float)
    max_drawdown = Column(Float)
    drop_days = Column(Integer, default=0)
    crash_count = Column(Integer, default=0)
    rsi = Column(Float)
    volume_ratio = Column(Float)
    pattern = Column(String(16), default="")
    max_limit_days = Column(Integer, default=0)
    target_price = Column(Float)
    stop_price = Column(Float)
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)
