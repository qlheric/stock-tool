# -*- coding: utf-8 -*-
"""权重快照表（B3 轻量护栏 · 2026-12-16）。

每次通过 `evolution_guardrails.apply_with_snapshot()` 变更因子权重前，先把**变更前**的
激活权重存一条快照 ⇒ 出问题可 `rollback_weights(snapshot_id)` 精确回退（A2 阶段2 的前置）。
"""
from sqlalchemy import Column, Integer, String, Text

from app.core.database import Base


class WeightSnapshot(Base):
    """因子权重变更前快照（回滚用）。"""

    __tablename__ = "weight_snapshot"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_key = Column(String(32), nullable=False, index=True)   # 快照标识（回滚入参）
    from_version = Column(String(32), default="")                   # 变更前版本（空=默认等权）
    weights_json = Column(Text, nullable=False)                     # 变更前权重 {factor: weight}
    reason = Column(String(200), default="")                        # 变更原因
    created_at = Column(String(20), default="")                     # 写入时刻 YYYY-MM-DD HH:MM:SS
