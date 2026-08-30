"""P2 限售解禁 ORM 模型：全市场解禁日历（按 symbol+free_date+free_type 幂等）。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class UnlockEvent(Base):
    """限售解禁事件（解禁日 + 解禁类型维度，同股同日多类型多行）。"""

    __tablename__ = "unlock_event"
    __table_args__ = (
        UniqueConstraint("symbol", "free_date", "free_type", name="uq_unlock_symbol_date_type"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    free_date = Column(String(10), nullable=False, index=True)  # 解禁日 YYYY-MM-DD
    free_type = Column(String(60), default="")  # 解禁类型（如 首发原股东限售股份）
    shares = Column(Float)  # 解禁股数（万股）
    able_shares = Column(Float)  # 实际可流通（万股）
    ratio = Column(Float)  # 占总股本比（%，已乘 100）
    created_at = Column(String(19), default="")
