# -*- coding: utf-8 -*-
"""C10 待拍决策「拍板」单测 —— 2026-12-16。"""
from __future__ import annotations

import pytest

from app.services import governance_decision_service as svc


@pytest.fixture()
def _tables():
    from app.core.database import SessionLocal
    from app.models.governance_decision import GovernanceDecision, GovernanceDecisionAudit

    db = SessionLocal()
    GovernanceDecision.__table__.create(bind=db.get_bind(), checkfirst=True)
    GovernanceDecisionAudit.__table__.create(bind=db.get_bind(), checkfirst=True)
    db.query(GovernanceDecisionAudit).delete()
    db.query(GovernanceDecision).delete()
    db.commit()
    yield db
    db.query(GovernanceDecisionAudit).delete()
    db.query(GovernanceDecision).delete()
    db.commit()
    db.close()


def test_create_and_list(_tables):
    d = svc.create_decision("要不要上线 X", summary="s", priority="P1", options=["A", "B"],
                            created_by="dsh", db=_tables)
    assert d["status"] == "pending" and d["priority"] == "P1" and d["options"] == ["A", "B"]
    pend = svc.list_decisions("pending", db=_tables)
    assert any(x["id"] == d["id"] for x in pend)
    aud = svc.list_audit(50, db=_tables)
    assert aud[0]["decision_id"] == d["id"] and aud[0]["action"] == "created"


def test_decide_requires_reason(_tables):
    d = svc.create_decision("t", db=_tables)
    with pytest.raises(ValueError):
        svc.decide(d["id"], "approve", reason="  ", db=_tables)
    assert svc.get_decision(d["id"], db=_tables)["status"] == "pending"


def test_decide_approve_and_conflict(_tables):
    d = svc.create_decision("t2", db=_tables)
    r = svc.decide(d["id"], "approve", choice="A", reason="可以", actor="老大", db=_tables)
    assert r["status"] == "approved" and r["decision_choice"] == "A" and r["decided_by"] == "老大"
    assert all(x["status"] != "pending" for x in svc.list_decisions("pending", db=_tables))
    with pytest.raises(svc.DecisionConflict):
        svc.decide(d["id"], "reject", reason="再拍", db=_tables)
    acts = [a["action"] for a in svc.list_audit(50, db=_tables) if a["decision_id"] == d["id"]]
    assert "created" in acts and "approve" in acts


def test_invalid_inputs(_tables):
    with pytest.raises(ValueError):
        svc.create_decision("", db=_tables)
    with pytest.raises(ValueError):
        svc.create_decision("x", priority="P9", db=_tables)
    d = svc.create_decision("x", db=_tables)
    with pytest.raises(ValueError):
        svc.decide(d["id"], "maybe", reason="r", db=_tables)
    with pytest.raises(LookupError):
        svc.decide(999999, "approve", reason="r", db=_tables)
