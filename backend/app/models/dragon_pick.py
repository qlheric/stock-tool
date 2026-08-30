"""微龙战法选股记录模型：记录每日精选 + 回填涨跌，用于胜率验证。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class DragonPick(Base):
    """微龙战法每日选股记录。

    pick_date: 选股日
    close: 选股日收盘价（回填基准）
    score: 综合评分
    margin_trend: 财务拐点结论（上行拐点/待确认/平淡）
    pct_1d/3d/5d: 后续涨跌幅（回填）
    """

    __tablename__ = "dragon_pick"
    __table_args__ = (
        UniqueConstraint("pick_date", "ts_code", name="uq_dragon_pick_date_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pick_date = Column(String(10), nullable=False, index=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    close = Column(Float)
    score = Column(Float)
    margin_trend = Column(String(10), default="")
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)
