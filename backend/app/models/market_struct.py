"""P1 市场结构 ORM 模型：龙虎榜 / 活跃营业部 / 概念指数 / 概念事件 / 北向历史。"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class LhbStock(Base):
    """龙虎榜个股（上榜日 + 上榜原因维度，同股同日多原因多行）。"""

    __tablename__ = "lhb_stock"
    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", "reason", name="uq_lhb_symbol_date_reason"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)  # 上榜日
    reason = Column(String(60), default="")  # 上榜原因
    close = Column(Float)
    pct_chg = Column(Float)
    lhb_net = Column(Float)  # 龙虎榜净买额（元）
    lhb_buy = Column(Float)
    lhb_sell = Column(Float)
    lhb_amount = Column(Float)
    market_amount = Column(Float)  # 市场总成交额（元）
    net_ratio = Column(Float)  # 净买额占总成交比 %
    amount_ratio = Column(Float)  # 龙虎榜成交额占总成交比 %
    turnover_rate = Column(Float)
    float_mv = Column(Float)  # 流通市值（元）
    interpret = Column(String(120), default="")  # 解读（如"2家机构买入"）
    # 上榜后 N 日涨跌幅（东财 stock_lhb_detail_em 自带，用于席位/机构胜率回测）
    ret_1d = Column(Float)
    ret_2d = Column(Float)
    ret_5d = Column(Float)
    ret_10d = Column(Float)


class LhbInstitution(Base):
    """龙虎榜机构买卖统计（机构净买榜，按 symbol+trade_date+reason 维度）。"""

    __tablename__ = "lhb_institution"
    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", "reason", name="uq_lhb_jg_symbol_date_reason"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    reason = Column(String(60), default="")
    close = Column(Float)
    pct_chg = Column(Float)
    jg_buy_count = Column(Integer)  # 买方机构数
    jg_sell_count = Column(Integer)  # 卖方机构数
    jg_net = Column(Float)  # 机构买入净额（元）


class LhbSeat(Base):
    """龙虎榜活跃营业部（游资席位）。"""

    __tablename__ = "lhb_seat"
    __table_args__ = (
        UniqueConstraint("seat_name", "trade_date", name="uq_lhb_seat_name_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    seat_name = Column(String(64), nullable=False, index=True)
    seat_code = Column(String(16), default="")
    trade_date = Column(String(10), nullable=False, index=True)
    buy_count = Column(Integer)
    sell_count = Column(Integer)
    buy_amount = Column(Float)
    sell_amount = Column(Float)
    net_amount = Column(Float)  # 总买卖净额（元）
    stocks = Column(Text, default="")  # 买入股票（空格分隔）


class ConceptDaily(Base):
    """同花顺概念指数日线（热度榜数据源）。"""

    __tablename__ = "concept_daily"
    __table_args__ = (
        UniqueConstraint("concept_code", "trade_date", name="uq_concept_code_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    concept_code = Column(String(10), nullable=False, index=True)  # 同花顺概念代码
    concept_name = Column(String(32), nullable=False, default="")
    trade_date = Column(String(10), nullable=False, index=True)
    open = Column(Float)
    high = Column(Float)
    low = Column(Float)
    close = Column(Float)
    volume = Column(Float)
    amount = Column(Float)


class ConceptEvent(Base):
    """同花顺概念概览（驱动事件，每日 50 条）。"""

    __tablename__ = "concept_event"
    __table_args__ = (
        UniqueConstraint("event_date", "concept_name", name="uq_concept_event_date_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_date = Column(String(10), nullable=False, index=True)
    concept_name = Column(String(32), nullable=False, default="")
    event = Column(Text, default="")  # 驱动事件描述
    leader = Column(String(64), default="")  # 龙头股
    member_count = Column(Integer)


class NorthFlowDaily(Base):
    """北向资金历史日度（东财 stock_hsgt_hist_em，2014 至今）。"""

    __tablename__ = "north_flow_daily"
    __table_args__ = (
        UniqueConstraint("trade_date", name="uq_north_flow_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)
    net_buy = Column(Float)  # 当日成交净买额（亿）
    buy_amount = Column(Float)  # 买入成交额（亿）
    sell_amount = Column(Float)  # 卖出成交额（亿）
    cum_net = Column(Float)  # 历史累计净买额（亿）
    hold_mv = Column(Float)  # 持股市值（亿）
    leader_name = Column(String(32), default="")  # 领涨股
    leader_pct = Column(Float)
    idx_name = Column(String(16), default="沪深300")  # 相关指数
    idx_pct = Column(Float)  # 指数涨跌幅
