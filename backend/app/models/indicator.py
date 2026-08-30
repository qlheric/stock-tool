"""指标数据模型：预计算指标缓存。

用途：个股分析页查询免重算；全市场选股扫描时只查不重算。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class IndicatorDaily(Base):
    """日线指标缓存（每日盘后由 fetch_indicators 预计算）。"""

    __tablename__ = "indicator_daily"
    __table_args__ = (
        UniqueConstraint("ts_code", "trade_date", name="uq_indicator_daily_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    trade_date = Column(String(10), nullable=False)

    ma5 = Column(Float)
    ma10 = Column(Float)
    ma20 = Column(Float)
    ma60 = Column(Float)
    ma120 = Column(Float)
    ma250 = Column(Float)
    ema12 = Column(Float)
    ema26 = Column(Float)
    boll_mid = Column(Float)
    boll_upper = Column(Float)
    boll_lower = Column(Float)
    macd_dif = Column(Float)
    macd_dea = Column(Float)
    macd = Column(Float)
    kdj_k = Column(Float)
    kdj_d = Column(Float)
    kdj_j = Column(Float)
    rsi6 = Column(Float)
    rsi14 = Column(Float)
    atr = Column(Float)
    vol_ratio = Column(Float)
    obv = Column(Float)
