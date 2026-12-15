# -*- coding: utf-8 -*-
"""因子权重版本表（A2 预埋 · 2026-12-16）。

用途：为「真实胜率反调因子权重」（A2）预埋版本化的权重存储 —— 现在 winning_pick 仍是等权
（z_gm + z_cl），**默认无激活行时行为逐值不变**；以后自动调权只需写新版本、停用旧版本。

字段：
- version       版本号（同一版本两个因子各一行）
- factor_name   因子名（gm_qoq = 毛利率环比 / cl_yoy = 合同负债同比）
- weight        权重（≥0，有限数；全 0 非法）
- effective_date 生效日 YYYY-MM-DD
- is_active     是否当前激活（同一时刻最多一个激活版本）
- source        来源（manual / future:winrate 等）
- rollback_of   回滚自哪个版本（审计）

注意：不并入旧短线链（2026-10-19 决策件红线）；模型建议**不得**直接改权重。
"""
from sqlalchemy import Boolean, Column, Float, Integer, String

from app.core.database import Base


class FactorWeight(Base):
    """因子权重版本化表（A2 预埋）。"""

    __tablename__ = "factor_weight"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version = Column(String(32), nullable=False, index=True)          # 版本号
    factor_name = Column(String(64), nullable=False)                  # gm_qoq / cl_yoy
    weight = Column(Float, nullable=False)                            # 权重 ≥0
    effective_date = Column(String(10), nullable=False, index=True)   # 生效日 YYYY-MM-DD
    is_active = Column(Boolean, nullable=False, default=False, index=True)
    source = Column(String(64), default="")                           # 来源
    rollback_of = Column(String(32), default="")                      # 回滚自哪版
    created_at = Column(String(20), default="")                       # 写入时刻 YYYY-MM-DD HH:MM:SS
