"""北向资金 / 融资融券 ORM 模型。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class NorthHold(Base):
    """北向（陆股通）个股持股（东财 stock_hsgt_individual_em，日度）。"""

    __tablename__ = "north_hold"
    __table_args__ = (
        UniqueConstraint("ts_code", "trade_date", name="uq_north_hold_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    trade_date = Column(String(10), nullable=False)
    hold_share = Column(Float)  # 持股数量（股）
    hold_mv = Column(Float)  # 持股市值（元）
    hold_ratio = Column(Float)  # 占流通股比例 %（如 6.12 表示 6.12%）
    pct_chg = Column(Float)  # 当日涨跌幅 %


class NorthSummary(Base):
    """北向资金汇总（东财 stock_hsgt_fund_flow_summary_em，日度）。"""

    __tablename__ = "north_summary"
    __table_args__ = (
        UniqueConstraint("item", "trade_date", name="uq_north_summary_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    item = Column(String(32), nullable=False)  # 北向/南向/沪股通/深股通等
    trade_date = Column(String(10), nullable=False)
    net_inflow = Column(Float)  # 当日净流入（元）
    buy_amount = Column(Float)  # 买入额
    sell_amount = Column(Float)  # 卖出额


class MarginDetail(Base):
    """融资融券个股明细（交易所官方源，日度）。"""

    __tablename__ = "margin_detail"
    __table_args__ = (
        UniqueConstraint("ts_code", "trade_date", name="uq_margin_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    trade_date = Column(String(10), nullable=False)
    margin_balance = Column(Float)  # 融资余额（元）
    margin_buy = Column(Float)  # 融资买入额
    short_balance = Column(Float)  # 融券余额
    short_volume = Column(Float)  # 融券余量（股）
