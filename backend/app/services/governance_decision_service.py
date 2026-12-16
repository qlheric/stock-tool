# -*- coding: utf-8 -*-
"""治理「待拍决策」服务（C10 · 2026-12-16）。

独立于 `decision_log_service`（个股交易台账；append-only 收益回填）——本模块是「要人拍板的事项」：
- `create_decision` 建一条 pending + 写 created 审计
- `list_decisions(status)` 列 pending / decided / all
- `decide(decision_id, action, choice, reason, actor)` 拍板：approve/reject/defer → 原子流转 + 写审计；
  非 pending 再拍 ⇒ DecisionConflict（409）；reason 必填（400）
- `list_audit(limit)` 审计链（只读；审计表没有任何改删入口）
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

from app.core.database import SessionLocal
from app.models.governance_decision import GovernanceDecision, GovernanceDecisionAudit

PRIORITIES = ("P0", "P1", "P2")
STATUSES = ("pending", "approved", "rejected", "deferred")
ACTION_TO_STATUS = {"approve": "approved", "reject": "rejected", "defer": "deferred"}
SOURCES = ("manual", "dsh", "system")


class DecisionConflict(Exception):
    """已决项再次拍板（→ HTTP 409）。"""


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _to_dict(r: GovernanceDecision) -> dict:
    try:
        options = json.loads(r.options_json or "[]")
    except (ValueError, TypeError):
        options = []
    return {
        "id": r.id, "title": r.title, "summary": r.summary, "priority": r.priority,
        "impact": r.impact, "options": options, "status": r.status, "source": r.source,
        "source_ref": r.source_ref, "created_by": r.created_by, "created_at": r.created_at,
        "decided_by": r.decided_by, "decided_at": r.decided_at,
        "decision_choice": r.decision_choice, "decision_reason": r.decision_reason,
    }


def create_decision(title: str, summary: str = "", priority: str = "P2", impact: str = "",
                    options: list[Any] | None = None, source: str = "manual",
                    source_ref: str = "", created_by: str = "dsh", db=None) -> dict:
    """创建一条待拍决策（写 pending + created 审计）。"""
    title = (title or "").strip()
    if not title:
        raise ValueError("title 必填")
    if priority not in PRIORITIES:
        raise ValueError(f"priority 必须是 {PRIORITIES}")
    if source not in SOURCES:
        raise ValueError(f"source 必须是 {SOURCES}")
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = GovernanceDecision(
            title=title[:200], summary=(summary or "")[:2000], priority=priority,
            impact=(impact or "")[:1000], options_json=json.dumps(options or [], ensure_ascii=False)[:20000],
            status="pending", source=source, source_ref=(source_ref or "")[:200],
            created_by=(created_by or "")[:40], created_at=_now(),
        )
        db.add(row)
        db.flush()
        db.add(GovernanceDecisionAudit(
            decision_id=row.id, action="created", actor=(created_by or "")[:40], reason="",
            prev_status="", next_status="pending", created_at=_now(),
        ))
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        if own:
            db.close()


def list_decisions(status: str = "all", db=None) -> list[dict]:
    """列决策：status = all / pending / decided（approved+rejected+deferred）。"""
    if status not in ("all", "pending", "decided"):
        raise ValueError("status 只能是 all / pending / decided")
    own = db is None
    if own:
        db = SessionLocal()
    try:
        q = db.query(GovernanceDecision)
        if status == "pending":
            q = q.filter(GovernanceDecision.status == "pending")
        elif status == "decided":
            q = q.filter(GovernanceDecision.status != "pending")
        rows = q.order_by(GovernanceDecision.id.desc()).all()
        return [_to_dict(r) for r in rows]
    finally:
        if own:
            db.close()


def get_decision(decision_id: int, db=None) -> dict | None:
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = db.query(GovernanceDecision).filter(GovernanceDecision.id == decision_id).first()
        return _to_dict(row) if row else None
    finally:
        if own:
            db.close()


def decide(decision_id: int, action: str, choice: str = "", reason: str = "",
           actor: str = "", db=None) -> dict:
    """拍板（approve/reject/defer）。reason 必填；非 pending ⇒ DecisionConflict；不存在 ⇒ LookupError。"""
    if action not in ACTION_TO_STATUS:
        raise ValueError("action 只能是 approve / reject / defer")
    if not (reason or "").strip():
        raise ValueError("reason 必填（拍板必须写理由）")
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = db.query(GovernanceDecision).filter(GovernanceDecision.id == decision_id).first()
        if row is None:
            raise LookupError(f"决策不存在: {decision_id}")
        if row.status != "pending":
            raise DecisionConflict(f"决策 {decision_id} 已是 {row.status}，不可重复拍板")
        prev = row.status
        nxt = ACTION_TO_STATUS[action]
        row.status = nxt
        row.decided_by = (actor or "")[:40]
        row.decided_at = _now()
        row.decision_choice = (choice or "")[:200]
        row.decision_reason = (reason or "").strip()[:1000]
        db.add(GovernanceDecisionAudit(
            decision_id=row.id, action=action, actor=(actor or "")[:40],
            reason=(reason or "").strip()[:1000], prev_status=prev, next_status=nxt, created_at=_now(),
        ))
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        if own:
            db.close()


def list_audit(limit: int = 50, db=None) -> list[dict]:
    """审计链（按 id 倒序，最多 limit 条）。只读。"""
    limit = max(1, min(int(limit or 50), 500))
    own = db is None
    if own:
        db = SessionLocal()
    try:
        rows = (db.query(GovernanceDecisionAudit)
                .order_by(GovernanceDecisionAudit.id.desc()).limit(limit).all())
        return [{"id": r.id, "decision_id": r.decision_id, "action": r.action, "actor": r.actor,
                 "reason": r.reason, "prev_status": r.prev_status, "next_status": r.next_status,
                 "created_at": r.created_at} for r in rows]
    finally:
        if own:
            db.close()
