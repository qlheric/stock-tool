# -*- coding: utf-8 -*-
"""待拍决策「拍板」API（C10 · 2026-12-16）。

前缀 `/api/v1/decisions`（main.py 自动发现 routers/*.py 并加 settings.api_prefix）：
- GET  /decisions?status=all|pending|decided
- POST /decisions {title, summary?, priority?, impact?, options?, source?, source_ref?, created_by?}
- POST /decisions/{id}/decide {action: approve|reject|defer, choice?, reason, actor?}
- GET  /decisions/audit?limit=50
"""
from fastapi import APIRouter, Body, HTTPException

from app.services import governance_decision_service as svc

router = APIRouter(prefix="/decisions", tags=["decisions"])


@router.get("")
def list_decisions(status: str = "all"):
    try:
        return {"code": 0, "msg": "ok", "data": svc.list_decisions(status)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("")
def create_decision(payload: dict = Body(...)):
    try:
        data = svc.create_decision(
            title=payload.get("title", ""), summary=payload.get("summary", ""),
            priority=payload.get("priority", "P2"), impact=payload.get("impact", ""),
            options=payload.get("options") if isinstance(payload.get("options"), list) else [],
            source=payload.get("source", "manual"), source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", "dsh"),
        )
        return {"code": 0, "msg": "ok", "data": data}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/audit")
def list_audit(limit: int = 50):
    return {"code": 0, "msg": "ok", "data": svc.list_audit(limit=limit)}


@router.post("/{decision_id}/decide")
def decide(decision_id: int, payload: dict = Body(...)):
    try:
        data = svc.decide(
            decision_id, action=payload.get("action", ""), choice=payload.get("choice", ""),
            reason=payload.get("reason", ""), actor=payload.get("actor", ""),
        )
        return {"code": 0, "msg": "ok", "data": data}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except svc.DecisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
