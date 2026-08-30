"""自选股 API 路由。"""
from typing import Optional

from fastapi import APIRouter, Body, HTTPException

from app.services.stock_service import resolve_ts_code
from app.services.watch_service import add_watch, list_watch, remove_watch

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


@router.get("")
def list_all():
    return {"code": 0, "msg": "ok", "data": list_watch()}


@router.post("")
def add(
    ts_code: str = Body(...),
    group_name: str = Body("默认"),
    note: str = Body(""),
):
    resolved = resolve_ts_code(ts_code)
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {ts_code}")
    result = add_watch(resolved, group_name=group_name, note=note)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


@router.delete("/{item_id}")
def remove(item_id: int):
    ok = remove_watch(item_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"自选项 {item_id} 不存在")
    return {"code": 0, "msg": "ok", "data": None}
