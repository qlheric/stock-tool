"""P3 交易日记 ORM 模型：交易日记 / 复盘日志。

TradeJournal：每笔观察/买卖记录，含买入逻辑、复盘结论、教训与情绪评分，用于纪律自查。
"""
from sqlalchemy import Column, Float, Integer, String, Text

from app.core.database import Base


class TradeJournal(Base):
    """交易日记：记录每笔交易的操作理由与事后复盘。"""

    __tablename__ = "trade_journal"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)  # 交易日 YYYY-MM-DD
    symbol = Column(String(8), nullable=False, index=True)  # 6位代码
    name = Column(String(32), default="")
    action = Column(String(8), default="observe")  # buy / sell / observe
    price = Column(Float)  # 成交价
    qty = Column(Float)  # 股数
    pnl_pct = Column(Float)  # 该笔盈亏 %（卖出/已实现时填）
    logic = Column(Text, default="")  # 买入逻辑/操作理由
    review = Column(Text, default="")  # 复盘结论（结果 vs 预期）
    lesson = Column(Text, default="")  # 教训（纪律问题等）
    mood = Column(Integer, default=3)  # 情绪评分 1-5（1=恐慌 5=贪婪，用于纪律自查）
    created_at = Column(String(19), default="")
