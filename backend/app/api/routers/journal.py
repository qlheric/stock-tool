"""P3 交易日记 API 路由：日记 CRUD + 复盘统计。"""
from fastapi import APIRouter, Body, HTTPException

from app.services import journal_service

router = APIRouter(prefix="/journal", tags=["journal"])


@router.get("")
def journal_list(limit: int = 100, action: str = "", days: int = 90):
    items = journal_service.list_journals(limit=limit, action=action)
    stats = journal_service.get_journal_stats(days=days)
    return {"code": 0, "msg": "ok", "data": {"items": items, "stats": stats}}


@router.post("")
def journal_create(
    trade_date: str = Body(""),
    symbol: str = Body(""),
    action: str = Body("observe"),
    price: float = Body(None),
    qty: float = Body(None),
    pnl_pct: float = Body(None),
    logic: str = Body(""),
    review: str = Body(""),
    lesson: str = Body(""),
    mood: int = Body(3),
):
    if not trade_date or not symbol:
        raise HTTPException(status_code=400, detail="trade_date 和 symbol 必填")
    row = journal_service.create_journal(
        trade_date=trade_date, symbol=symbol, action=action, price=price, qty=qty,
        pnl_pct=pnl_pct, logic=logic, review=review, lesson=lesson, mood=mood,
    )
    return {"code": 0, "msg": "ok", "data": row}


@router.put("/{journal_id}")
def journal_update(journal_id: int, fields: dict = Body(...)):
    row = journal_service.update_journal(journal_id, **fields)
    if row is None:
        raise HTTPException(status_code=404, detail="日记不存在")
    return {"code": 0, "msg": "ok", "data": row}


@router.get("/loss-attribution")
def loss_attribution(days: int = 180):
    """亏损归因：按操作/情绪/亏损幅度统计主要亏在哪。"""
    return {"code": 0, "msg": "ok", "data": journal_service.get_loss_attribution(days=days)}


@router.delete("/{journal_id}")
def journal_delete(journal_id: int):
    if not journal_service.delete_journal(journal_id):
        raise HTTPException(status_code=404, detail="日记不存在")
    return {"code": 0, "msg": "ok", "data": {"id": journal_id}}
