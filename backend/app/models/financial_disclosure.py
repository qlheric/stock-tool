# -*- coding: utf-8 -*-
"""业绩披露落库模型（Beta 4.0 step① 补数据：forecast 业绩预告 / express 业绩快报）。

与 financial_factor（fina_indicator，5 因子）互补；本组表保留**全部披露记录**（含预告→修正
多条），不做「取最新 ann_date」去重 —— 因为「超预期」因子的 point-in-time 语义要求：
截面日 T 用的应是 **T 当日可见的那次披露**（可能是首次预告，而非后来的更正）。

口径（铁律）：
- ann_date = 公告日（可用时点，point-in-time），end_date = 报告期；两者都存，回放只用 ann_date。
- ⚠️ 单位（Tushare 原值，两接口不一致，落库保持原值、算因子时归一）：
  · forecast 净利类 = **万元**；p_change = %；
  · express 营收/净利/资产类 = **元**；diluted_roe = %；diluted_eps/bps 原值。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class FinancialForecast(Base):
    """业绩预告（报告期粒度，按 ts_code+end_date+ann_date 唯一，保留全部披露）。"""

    __tablename__ = "financial_forecast"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", "ann_date", name="uq_fc_ts_end_ann"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)   # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), nullable=False)   # 公告日 YYYY-MM-DD（point-in-time）
    type = Column(String(10), default="")           # 预告类型：预增/略增/续盈/扭亏/略减/预减/续亏/首亏/减亏/不确定
    p_change_min = Column(Float)                    # 预告净利变动幅度下限 %
    p_change_max = Column(Float)                    # 预告净利变动幅度上限 %
    net_profit_min = Column(Float)                  # 预告净利下限（万元）
    net_profit_max = Column(Float)                  # 预告净利上限（万元）
    last_parent_net = Column(Float)                 # 去年同期归母净利（万元）
    first_ann_date = Column(String(10), default="")  # 首次公告日 YYYY-MM-DD
    update_flag = Column(String(10), default="")     # 是否最新（0=最新；含更正标记时取 0 那条）


class FinancialExpress(Base):
    """业绩快报（报告期粒度，按 ts_code+end_date+ann_date 唯一）。"""

    __tablename__ = "financial_express"
    __table_args__ = (
        UniqueConstraint("ts_code", "end_date", "ann_date", name="uq_ex_ts_end_ann"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    end_date = Column(String(10), nullable=False)   # 报告期 YYYY-MM-DD
    ann_date = Column(String(10), nullable=False)   # 公告日 YYYY-MM-DD（point-in-time）
    revenue = Column(Float)                         # 营业收入（万元）
    operate_profit = Column(Float)                  # 营业利润（万元）
    total_profit = Column(Float)                    # 利润总额（万元）
    n_income = Column(Float)                        # 净利润（万元）
    total_assets = Column(Float)                    # 总资产（万元）
    total_hldr_eqy_exc_min_int = Column(Float)      # 归母净资产（万元）
    diluted_eps = Column(Float)                     # 稀释每股收益
    diluted_roe = Column(Float)                     # 稀释净资产收益率 %
    yoy_net_profit = Column(Float)                  # 净利润同比差额（万元）
    bps = Column(Float)                             # 每股净资产
    update_flag = Column(String(10), default="")     # 是否最新
