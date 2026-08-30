"""模拟盘 API 路由。"""
from typing import Optional

from fastapi import APIRouter, Body, HTTPException

from app.services.sim_service import (
    check_stop_loss,
    close_position,
    list_positions,
    list_trades,
    open_position,
)
from app.services.stock_service import resolve_ts_code

router = APIRouter(prefix="/sim", tags=["sim"])


@router.get("/positions")
def positions():
    return {"code": 0, "msg": "ok", "data": list_positions()}


@router.post("/open")
def open_pos(
    code: str = Body(...),
    strategy: str = Body("manual"),
    stop_loss: float = Body(0.08),
):
    ts_code = resolve_ts_code(code)
    if ts_code is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {code}")
    result = open_position(ts_code, strategy=strategy, stop_loss=stop_loss)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.post("/close/{position_id}")
def close_pos(position_id: int, payload: Optional[dict] = Body(None)):
    """平仓（前端 POST {reason}；body 可选，缺省"手动平仓"）。"""
    reason = "手动平仓"
    if payload and isinstance(payload, dict) and payload.get("reason"):
        reason = str(payload["reason"])
    result = close_position(position_id, reason=reason)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.post("/check-stop")
def check_stop():
    result = check_stop_loss()
    return {"code": 0, "msg": "ok", "data": result}


@router.get("/trades")
def trades(limit: int = 30):
    return {"code": 0, "msg": "ok", "data": list_trades(limit=limit)}
