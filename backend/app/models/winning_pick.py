# -*- coding: utf-8 -*-
"""必胜股票排序落库模型（新工程攻坚：必胜股票筛选引擎的产品化）。

每天盘后用最新业绩验证因子（毛利率环比 + 合同负债同比）算 z-score 组合分，
排序选 top（必胜候选），落库供决策台展示。

铁律：point-in-time（ann_date ≤ 今天的最新因子）；组合分 = 截面 z-score 等权。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class WinningPick(Base):
    """必胜股票候选（pick_date + ts_code 唯一，可重跑覆盖）。"""

    __tablename__ = "winning_pick"
    __table_args__ = (
        UniqueConstraint("pick_date", "ts_code", name="uq_winning_pick_date_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pick_date = Column(String(10), nullable=False, index=True)  # 选股日 YYYY-MM-DD
    ts_code = Column(String(16), nullable=False, index=True)
    name = Column(String(30), default="")
    rank = Column(Integer, default=0)                # 排名（1 起）
    combo_score = Column(Float)                      # z-score 组合分
    gross_margin_qoq = Column(Float)                 # 毛利率环比（pp）
    contract_liab_yoy = Column(Float)                # 合同负债同比（%）
    regime = Column(String(10), default="")          # 选股日环境四态（冰点/退潮/复苏/高潮）
    stop_pct = Column(Float)                         # 建议止损（%），执行层固定止损·无止盈
    position_cap = Column(Float)                     # 单票仓位上限（%），默认 5.0
