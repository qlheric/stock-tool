# -*- coding: utf-8 -*-
"""治理「待拍决策」模型（C10 · 2026-12-16）。

与个股交易台账 `decision_log`（BUY/HOLD/SELL/AVOID、收益回填）**完全分开**：
此处是「要老大/DSH 拍板的事项」：governance_decision 存当前状态，governance_decision_audit 只追加审计链。
"""
from sqlalchemy import Column, Integer, String, Text

from app.core.database import Base


class GovernanceDecision(Base):
    """一条待拍/已拍决策。status: pending / approved / rejected / deferred。"""

    __tablename__ = "governance_decision"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    summary = Column(String(2000), default="")
    priority = Column(String(4), default="P2")          # P0 / P1 / P2
    impact = Column(String(1000), default="")           # 代价/错了会怎样
    options_json = Column(Text, default="[]")           # 可选项（JSON 数组）
    status = Column(String(16), default="pending", index=True)  # pending/approved/rejected/deferred
    source = Column(String(16), default="manual")       # manual / dsh / system
    source_ref = Column(String(200), default="")
    created_by = Column(String(40), default="")
    created_at = Column(String(40), default="")
    decided_by = Column(String(40), default="")
    decided_at = Column(String(40), default="")
    decision_choice = Column(String(200), default="")
    decision_reason = Column(String(1000), default="")


class GovernanceDecisionAudit(Base):
    """只追加审计链（没有 UPDATE / DELETE 入口）。"""

    __tablename__ = "governance_decision_audit"

    id = Column(Integer, primary_key=True, autoincrement=True)
    decision_id = Column(Integer, nullable=False, index=True)
    action = Column(String(16), nullable=False)          # created / approve / reject / defer
    actor = Column(String(40), default="")
    reason = Column(String(1000), default="")
    prev_status = Column(String(16), default="")
    next_status = Column(String(16), default="")
    created_at = Column(String(40), default="")
