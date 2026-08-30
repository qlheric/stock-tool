"""自选股 ORM 模型。"""
from sqlalchemy import Column, Integer, String, UniqueConstraint

from app.core.database import Base


class WatchItem(Base):
    __tablename__ = "watch_item"
    __table_args__ = (
        UniqueConstraint("ts_code", "group_name", name="uq_watch_ts_group"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(8), nullable=False)
    group_name = Column(String(32), default="默认")
    note = Column(String(100), default="")
    sort_order = Column(Integer, default=0)
    created_at = Column(String(19), default="")
