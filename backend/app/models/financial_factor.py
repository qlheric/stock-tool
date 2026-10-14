# -*- coding: utf-8 -*-
"""财务因子落库模型（任务13 首批 5 因子）。

口径（学习笔记 2026-09-06 权威 + 四表字段实测）：
- 主源 fina_indicator：roe / grossprofit_margin / netprofit_margin / dt_netprofit_yoy / debt_to_assets
  五个因子字段全有（实测确认，单位=%）；比率类字段官方算好，不自算。
- comp_type（公司类型）fina_indicator 表没有（实测缺失），从 income 表补齐，
  用于过滤金融股（银行2/保险3/证券4 的毛利率无意义、负债率天然高）。
- 去重：同一 end_date（报告期）多次披露（预告/快报/正式报/更正），取最新 ann_date。
- T-1 可见纪律：end_date 存报告期，ann_date 存可用时点，回放只用 ann_date ≤ 回放日。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class FinancialFactor(Base):
    """财务因子（报告期粒度，去重后每 ts_code+end_date 唯一）。"""

    __tablename__ = "financial_factor"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", name="uq_fin_factor_ts_end"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)  # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), default="")       # 公告日（可用时点，去重取最新）
    comp_type = Column(Integer, default=1)          # 公司类型 1一般工商业 2银行 3保险 4证券
    roe = Column(Float)                             # 净资产收益率 %
    grossprofit_margin = Column(Float)              # 毛利率 %
    netprofit_margin = Column(Float)                # 净利率 %
    dt_netprofit_yoy = Column(Float)                # 扣非净利润同比 %
    debt_to_assets = Column(Float)                  # 资产负债率 %
    or_yoy = Column(Float)                          # 营收同比 %（营业收入同比增长率）
    q_sales_yoy = Column(Float)                     # 单季营收同比 %（单季营收同比增长率）
