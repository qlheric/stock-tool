# -*- coding: utf-8 -*-
"""一致预期落库模型（Beta 4.0 新工程第二步：超预期因子的「一致预期」侧）。

数据源：akshare `stock_profit_forecast_ths`（同花顺，东财 `stock_profit_forecast_em` 本机报错）
—— indicator="预测年报净利润"，返回 {年度, 预测机构数, 最小值, 均值, 最大值, 行业平均数}。

口径（铁律 + 已知限制）：
- **一致预期是「当前快照」**，不是历史序列（分析师预期随时修正，历史不可得）。
  ⇒ 历史回测的「预告净利 vs 一致预期」超预期因子**有 point-in-time 局限**，
    只能用「预告净利 vs 去年同期净利（last_parent_net，financial_forecast 已落库）」做历史替代；
    一致预期快照用于**实时选股**（当天超预期）。
- 单位：净利润均值 = **亿元**（同花顺原值）；year = 预测年度（YYYY）。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ConsensusForecast(Base):
    """一致预期净利润快照（按 ts_code+year+trade_date 唯一，快照覆盖式更新）。"""

    __tablename__ = "consensus_forecast"
    __table_args__ = (
        UniqueConstraint("ts_code", "year", "trade_date", name="uq_cs_ts_year_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    year = Column(String(4), nullable=False)        # 预测年度 YYYY
    trade_date = Column(String(10), nullable=False)  # 快照日期 YYYY-MM-DD
    forecast_np = Column(Float)                      # 预测净利润均值（亿元）
    forecast_np_min = Column(Float)                  # 预测净利润最小值（亿元）
    forecast_np_max = Column(Float)                  # 预测净利润最大值（亿元）
    n_institution = Column(Integer)                  # 预测机构数
