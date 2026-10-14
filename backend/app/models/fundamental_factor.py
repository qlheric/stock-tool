# -*- coding: utf-8 -*-
"""业绩验证因子落库模型（新工程攻坚：必胜股票筛选引擎的因子层）。

因子从已落库的财报数据算得（point-in-time 用 ann_date 披露日）：
- surprise_yoy  超预期同比：业绩预告净利同比（p_change 中值，financial_forecast）
- gross_margin_qoq 毛利率环比：本期 - 上期（financial_factor.grossprofit_margin）
- ocf_to_np     OCF÷净利：经营现金流净额 ÷ 净利润（financial_cash_flow）
- contract_liab_yoy 合同负债同比：本期/上期 - 1（financial_balance_sheet）

铁律：ann_date = 公告日（point-in-time），end_date = 报告期；回放只用 ann_date。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class FundamentalFactor(Base):
    """业绩验证因子（报告期粒度，按 ts_code+end_date+ann_date 唯一）。"""

    __tablename__ = "fundamental_factor"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", "ann_date", name="uq_ff_ts_end_ann"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)   # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), nullable=False)   # 公告日 YYYY-MM-DD（point-in-time）
    surprise_yoy = Column(Float)                    # 超预期同比（预告净利同比 %）
    gross_margin_qoq = Column(Float)                # 毛利率环比（pp）
    ocf_to_np = Column(Float)                       # OCF÷净利（比率）
    contract_liab_yoy = Column(Float)               # 合同负债同比（%）
    capex_to_assets = Column(Float)                 # CapEx÷总资产（比率，资本开支强度）
