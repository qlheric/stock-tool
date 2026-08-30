"""个股所属板块映射模型（新浪行业，供个股页展示）。"""
from sqlalchemy import Column, Integer, String, UniqueConstraint

from app.core.database import Base


class StockBoard(Base):
    """个股 → 所属板块映射（新浪 49 个行业）。"""

    __tablename__ = "stock_board"
    __table_args__ = (
        UniqueConstraint("symbol", name="uq_stock_board_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(10), nullable=False, index=True)  # 6位代码
    name = Column(String(30), default="")
    board = Column(String(30), nullable=False)  # 所属板块名（新浪行业）
