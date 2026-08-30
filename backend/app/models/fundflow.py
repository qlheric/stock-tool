"""资金流向 ORM 模型。

数据源策略（东财个股主力资金接口在本环境不可用，采用替代组合）：
- big_deal:     大单成交明细（东财，盘中实时）
- industry_flow: 行业资金流（东财，板块级）
- 个股级资金代理：北向持股 + 融资融券（见 north_flow / margin 表）
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class BigDeal(Base):
    """大单成交记录（东财 stock_fund_flow_big_deal，最新 5000 条滚动）。

    说明：同一时间同价可能存在多笔（分批成交），故不设唯一约束；
    幂等性由"先清当日再插入"保证（见 ingest_ext.upsert_big_deals）。
    """

    __tablename__ = "big_deal"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_time = Column(String(19), nullable=False)  # YYYY-MM-DD HH:MM:SS
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    price = Column(Float)
    vol = Column(Float)  # 手
    amount = Column(Float)  # 元
    deal_type = Column(String(8), default="")  # 买入/卖出


class IndustryFlow(Base):
    """行业资金流（东财 stock_fund_flow_industry，板块级日度）。"""

    __tablename__ = "industry_flow"
    __table_args__ = (
        UniqueConstraint("industry", "trade_date", name="uq_industry_flow_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    industry = Column(String(32), nullable=False, index=True)
    trade_date = Column(String(10), nullable=False)
    main_net_inflow = Column(Float)  # 主力净流入（元）
    pct_chg = Column(Float)  # 板块涨跌幅 %
    leader_name = Column(String(32), default="")  # 领涨股
    leader_pct = Column(Float)  # 领涨股涨幅 %
