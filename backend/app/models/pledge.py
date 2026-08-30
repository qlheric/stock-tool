"""P2 排雷 ORM 模型：股权质押风险。

- PledgeRatio：全市场个股质押比例（symbol + trade_date 唯一）
- PledgeDetail：股东级质押明细（symbol + holder + start_date 唯一）
- PledgeProfile：市场整体质押概况日度序列（trade_date 唯一）
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class PledgeRatio(Base):
    """个股质押比例（东财 stock_gpzy_pledge_ratio_em，约 2294 行/日）。"""

    __tablename__ = "pledge_ratio"
    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", name="uq_pledge_ratio_symbol_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    trade_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    industry = Column(String(30), default="")  # 所属行业
    pledge_ratio = Column(Float)  # 质押比例 %
    pledge_shares = Column(Float)  # 质押股数（万股）
    pledge_mv = Column(Float)  # 质押市值（万元）
    pledge_count = Column(Integer)  # 质押笔数
    pledge_shares_unlimit = Column(Float)  # 无限售股质押数
    pledge_shares_limit = Column(Float)  # 限售股质押数
    pct_1y = Column(Float)  # 近一年涨跌幅 %


class PledgeDetail(Base):
    """股东级质押明细（东财 stock_gpzy_pledge_ratio_detail_em，约 12.6 万行）。

    2026-08-15 实测：同一股东/同一机构/同一起始日存在多笔不同金额的质押，
    无法用业务键唯一约束 —— 不建 UNIQUE，仅靠采集侧全字段去重防分页重复。
    """

    __tablename__ = "pledge_detail"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(8), nullable=False, index=True)
    name = Column(String(32), default="")
    holder = Column(String(64), nullable=False)  # 股东名称
    pledge_shares = Column(Float)  # 质押股份数量
    holder_ratio = Column(Float)  # 占所持股份比例 %
    total_ratio = Column(Float)  # 占总股本比例 %
    institution = Column(String(64), default="")  # 质押机构
    latest_price = Column(Float)  # 最新价
    pledge_close = Column(Float)  # 质押日收盘价
    est_close_line = Column(Float)  # 预估平仓线
    start_date = Column(String(10), nullable=False)  # 质押开始日期
    end_date = Column(String(10), default="")  # 质押结束日期
    status = Column(String(16), default="")  # 状态


class PledgeProfile(Base):
    """市场整体质押概况（东财 stock_gpzy_profile_em，日度序列）。"""

    __tablename__ = "pledge_profile"
    __table_args__ = (
        UniqueConstraint("trade_date", name="uq_pledge_profile_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)
    total_ratio = Column(Float)  # A股质押总比例 %
    company_count = Column(Integer)  # 质押公司数量
    deal_count = Column(Integer)  # 质押笔数
    total_shares = Column(Float)  # 质押总股数
    total_mv = Column(Float)  # 质押总市值
    idx300 = Column(Float)  # 沪深300指数
    idx_pct = Column(Float)  # 涨跌幅 %
