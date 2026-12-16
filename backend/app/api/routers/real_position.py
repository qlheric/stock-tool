"""真实持仓 API 路由（手动录入，买卖流水，实时盈亏）。"""
from typing import Optional

from fastapi import APIRouter, Body, HTTPException

from app.services.real_position_service import (
    buy,
    delete_position,
    list_positions,
    list_trades,
    sell,
    set_stop,
)
from app.services.real_trade_import import import_trades

router = APIRouter(prefix="/real-position", tags=["real-position"])


@router.get("/positions")
def positions():
    """当前持仓（含实时价/浮盈，腾讯 qt 轻量）。"""
    try:
        return {"code": 0, "msg": "ok", "data": list_positions()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"持仓查询失败: {exc}", "data": []}


@router.get("/trades")
def trades(limit: int = 50):
    """买卖流水。"""
    try:
        return {"code": 0, "msg": "ok", "data": list_trades(limit=limit)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"流水查询失败: {exc}", "data": []}


@router.post("/buy")
def add_buy(
    ts_code: str = Body(...),
    price: float = Body(...),
    qty: int = Body(...),
    trade_date: str = Body(""),
    stop_price: Optional[float] = Body(None),
    note: str = Body(""),
):
    """买入（建仓/加仓，加权成本）。"""
    result = buy(ts_code, price, qty, trade_date, stop_price, note)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.post("/sell")
def add_sell(
    ts_code: str = Body(...),
    price: float = Body(...),
    qty: int = Body(...),
    trade_date: str = Body(""),
    reason: str = Body(""),
):
    """卖出（部分/全部，自动算盈亏）。"""
    result = sell(ts_code, price, qty, trade_date, reason)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.post("/{position_id}/stop")
def update_stop(position_id: int, stop_price: Optional[float] = Body(None)):
    """设置/取消止损价。"""
    result = set_stop(position_id, stop_price)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.delete("/{position_id}")
def remove(position_id: int):
    """删除持仓记录。"""
    result = delete_position(position_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.post("/import")
def import_real_trades(payload: dict = Body(...)):
    """实盘成交导入（A7）：payload = {csv_text?: str, rows?: [{trade_date, code, action, price, qty, reason}], dry_run?: bool}。"""
    src = payload.get("csv_text") if isinstance(payload, dict) else None
    if not src and isinstance(payload, dict) and isinstance(payload.get("rows"), list):
        src = payload["rows"]
    if not src:
        raise HTTPException(status_code=400, detail="需要 csv_text 或 rows")
    try:
        return {"code": 0, "msg": "ok", "data": import_trades(src, dry_run=bool(payload.get("dry_run")))}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
