"""B3 涨停四池 + 涨停揭秘 + 同花顺热点 ORM 模型。

全部以 (trade_date, symbol) 唯一约束幂等（同股同日一行）。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ZtPool(Base):
    """涨停池（东财 getTopicZTPool）。"""

    __tablename__ = "zt_pool"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_zt_pool_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    price = Column(Float)
    pct = Column(Float)
    amount = Column(Float)
    float_cap = Column(Float)
    turnover = Column(Float)
    limit_days = Column(Integer)
    first_seal = Column(String(8), default="")
    last_seal = Column(String(8), default="")
    seal_fund = Column(Float)
    break_times = Column(Integer)
    industry = Column(String(30), default="")
    zt_days = Column(Integer)
    zt_count = Column(Integer)


class ZbPool(Base):
    """炸板池（东财 getTopicZBPool，涨停后开板）。"""

    __tablename__ = "zb_pool"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_zb_pool_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    price = Column(Float)
    limit_price = Column(Float)
    pct = Column(Float)
    turnover = Column(Float)
    first_seal = Column(String(8), default="")
    break_times = Column(Integer)
    amplitude = Column(Float)
    speed = Column(Float)
    industry = Column(String(30), default="")


class DtPool(Base):
    """跌停池（东财 getTopicDTPool）。"""

    __tablename__ = "dt_pool"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_dt_pool_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    price = Column(Float)
    pct = Column(Float)
    turnover = Column(Float)
    seal_fund = Column(Float)
    last_seal = Column(String(8), default="")
    dt_days = Column(Integer)
    open_times = Column(Integer)
    industry = Column(String(30), default="")


class YztPool(Base):
    """昨日涨停池（东财 getYesterdayZTPool，昨涨停今表现，算晋级率）。"""

    __tablename__ = "yzt_pool"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_yzt_pool_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    price = Column(Float)
    pct = Column(Float)
    turnover = Column(Float)
    amplitude = Column(Float)
    speed = Column(Float)
    y_limit_days = Column(Integer)
    industry = Column(String(30), default="")


class ThsLimitUp(Base):
    """同花顺涨停揭秘（涨停原因题材 + 封板质量）。"""

    __tablename__ = "ths_limit_up"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_ths_limit_up_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    price = Column(Float)
    pct = Column(Float)
    reason = Column(String(120), default="")
    board_type = Column(String(16), default="")
    seal_rate = Column(Float)
    break_times = Column(Integer)
    seal_amount = Column(Float)
    high_days = Column(String(16), default="")
    first_time = Column(String(8), default="")
    is_again = Column(Integer)


class ThsHot(Base):
    """同花顺热点（当日强势股 + 题材归因）。"""

    __tablename__ = "ths_hot"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_ths_hot_date_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    reason = Column(String(120), default="")
    close = Column(Float)
    change = Column(Float)
    pct = Column(Float)
    turnover = Column(Float)
    amount = Column(Float)
    dde_net = Column(Float)
    market = Column(String(8), default="")
