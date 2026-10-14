# -*- coding: utf-8 -*-
"""财务报表落库模型（Beta 4.0 新工程第二步：合同负债/预付款 + CapEx/OCF）。

与 financial_factor（fina_indicator 5 因子）、financial_disclosure（预告/快报）互补。
本组只存「业绩验证因子」需要的关键字段，不落全表（balancesheet 152 列 / cashflow 97 列）。

口径（铁律）：
- ann_date = 公告日（point-in-time），end_date = 报告期；两者都存，回放只用 ann_date。
- 单位：Tushare 原值 = **元**（合同负债/预付款/总资产/CapEx/OCF/净利/自由现金流）。
- 保留全部披露记录（更正/多次披露），按 ts_code+end_date+ann_date 唯一，不去重。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class FinancialBalanceSheet(Base):
    """资产负债表关键字段（合同负债/预付款/预收款/总资产）。"""

    __tablename__ = "financial_balance_sheet"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", "ann_date", name="uq_bs_ts_end_ann"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)   # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), nullable=False)   # 公告日 YYYY-MM-DD（point-in-time）
    contract_liab = Column(Float)                    # 合同负债（元）
    prepayment = Column(Float)                       # 预付款项（元）
    adv_receipts = Column(Float)                     # 预收款项（元）
    total_assets = Column(Float)                     # 总资产（元）


class FinancialCashFlow(Base):
    """现金流量表关键字段（CapEx 代理/OCF/净利/自由现金流）。"""

    __tablename__ = "financial_cash_flow"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", "ann_date", name="uq_cf_ts_end_ann"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)   # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), nullable=False)   # 公告日 YYYY-MM-DD（point-in-time）
    c_pay_acq_const_fiolta = Column(Float)           # 购建固定资产等支付的现金（CapEx 代理，元）
    n_cashflow_act = Column(Float)                   # 经营活动现金流量净额（OCF，元）
    net_profit = Column(Float)                       # 净利润（元）
    free_cashflow = Column(Float)                    # 自由现金流（元）
