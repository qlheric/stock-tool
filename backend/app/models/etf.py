"""ETF / 指数基金 ORM 模型。

场内 ETF 与场外指数基金（ETF 联接/普通指数）分开存储。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class EtfSpot(Base):
    """场内 ETF 实时行情（东财 fund_etf_spot_em）。"""

    __tablename__ = "etf_spot"
    __table_args__ = (UniqueConstraint("symbol", "snapshot_date", name="uq_etf_spot"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(64), default="")
    snapshot_date = Column(String(10), nullable=False)
    price = Column(Float)  # 最新价
    iopv = Column(Float)  # IOPV 实时估值
    premium_rate = Column(Float)  # 折溢价率 %
    pct_chg = Column(Float)  # 涨跌幅
    amount = Column(Float)  # 成交额
    volume = Column(Float)  # 成交量
    turnover_rate = Column(Float)  # 换手率
    total_mv = Column(Float)  # 总市值（规模近似）


class FundIndex(Base):
    """场外指数基金（东财 fund_info_index_em）：ETF联接/普通指数。"""

    __tablename__ = "fund_index"
    __table_args__ = (UniqueConstraint("symbol", name="uq_fund_index_symbol"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(64), default="")
    nav = Column(Float)  # 单位净值
    nav_date = Column(String(10), default="")
    pct_chg = Column(Float)  # 日增长率
    ret_1w = Column(Float)
    ret_1m = Column(Float)
    ret_3m = Column(Float)
    ret_6m = Column(Float)
    ret_1y = Column(Float)
    ret_2y = Column(Float)
    ret_3y = Column(Float)
    fee_rate = Column(Float)  # 手续费 %
    min_purchase = Column(String(16), default="")
    track_index = Column(String(32), default="")  # 跟踪标的
    track_type = Column(String(16), default="")  # 跟踪方式
