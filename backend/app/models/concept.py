"""东财概念板块成分股映射模型（2026-08-26 新增）。

说明：
- 数据源 = 东财 push2 clist（自实现直连，当前环境稳定可用；akshare 封装不可靠）。
- 与已有 market_struct 的 concept_daily（同花顺概念指数日线）区分：
  concept_daily 存"概念指数行情"，本表存"概念板块 → 成分股映射"及"概念板块当日涨幅/领涨股"，
  是两级进化架构"板块内单独进化"的板块粒度数据基础。

表：
- concept_board：概念板块（BK码/名称/当日涨跌幅/领涨股/上涨下跌家数等）
- concept_member：概念板块成分股（BK码 → 股票 映射 + 当日涨跌幅）
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ConceptBoard(Base):
    """东财概念板块快照（概念板块列表 + 当日表现）。"""

    __tablename__ = "concept_board"
    __table_args__ = (
        UniqueConstraint("concept_code", "trade_date", name="uq_concept_board_code_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    concept_code = Column(String(10), nullable=False, index=True)  # 东财概念 BK码，如 BK0679
    concept_name = Column(String(32), nullable=False, default="")
    trade_date = Column(String(10), nullable=False, index=True)  # 采集日
    pct_chg = Column(Float)  # 概念板块当日涨跌幅 %
    lead_stock = Column(String(32), default="")  # 领涨股名
    lead_stock_code = Column(String(10), default="")  # 领涨股代码
    up_count = Column(Integer, default=0)  # 上涨家数
    down_count = Column(Integer, default=0)  # 下跌家数
    total_mv = Column(Float)  # 板块总市值（元）
    main_inflow = Column(Float)  # 主力净流入（元）
    source = Column(String(16), default="em")  # 数据源标识
    created_at = Column(String(19), default="")


class ConceptMember(Base):
    """东财概念板块成分股映射（板块 → 成分股 + 当日表现）。"""

    __tablename__ = "concept_member"
    __table_args__ = (
        UniqueConstraint("concept_code", "symbol", "trade_date", name="uq_concept_member"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    concept_code = Column(String(10), nullable=False, index=True)  # 所属概念板块 BK码
    concept_name = Column(String(32), default="")
    symbol = Column(String(10), nullable=False, index=True)  # 6位股票代码
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)  # 采集日
    pct_chg = Column(Float)  # 该股当日涨跌幅 %
    source = Column(String(16), default="em")
