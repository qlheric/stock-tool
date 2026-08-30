"""K线行情 ORM 模型（日线 / 分钟线）。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class KlineDaily(Base):
    __tablename__ = "kline_daily"
    __table_args__ = (
        UniqueConstraint("ts_code", "trade_date", name="uq_kline_daily_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    trade_date = Column(String(10), nullable=False)  # YYYY-MM-DD
    open = Column(Float)
    high = Column(Float)
    low = Column(Float)
    close = Column(Float)
    pre_close = Column(Float)
    pct_chg = Column(Float)  # 涨跌幅 %
    vol = Column(Float)  # 手
    amount = Column(Float)  # 元
    adj_factor = Column(Float, default=1.0)  # 复权因子（暂存1.0，价格为前复权价）


class KlineMinute(Base):
    __tablename__ = "kline_minute"
    __table_args__ = (
        UniqueConstraint("ts_code", "trade_time", "freq", name="uq_kline_minute_ts_time_freq"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    freq = Column(String(4), nullable=False)  # 1 / 5 / 15 / 30 / 60
    trade_time = Column(String(19), nullable=False)  # YYYY-MM-DD HH:MM:SS
    open = Column(Float)
    high = Column(Float)
    low = Column(Float)
    close = Column(Float)
    vol = Column(Float)  # 手
    amount = Column(Float)  # 元
