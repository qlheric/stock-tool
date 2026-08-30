"""P0 风控 API 路由：年度收益 / 回撤预警 / 交易计划 / 持仓集中度。"""
from fastapi import APIRouter, Body, HTTPException

from app.services import risk_service

router = APIRouter(prefix="/risk", tags=["risk"])


# ---------------- 年度收益仪表盘 ----------------

@router.get("/dashboard")
def dashboard():
    return {"code": 0, "msg": "ok", "data": risk_service.get_dashboard()}


# ---------------- 资金账本 ----------------

@router.get("/capital")
def capital_list():
    return {"code": 0, "msg": "ok", "data": risk_service.list_capital()}


@router.post("/capital")
def capital_add(
    entry_date: str = Body(...),
    entry_type: str = Body(...),
    amount: float = Body(...),
    note: str = Body(""),
):
    result = risk_service.add_capital(entry_date, entry_type, amount, note)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"code": 0, "msg": "ok", "data": result}


# ---------------- 权益快照 + 回撤预警 ----------------

@router.post("/snapshot")
def snapshot(intraday: bool = False):
    return {"code": 0, "msg": "ok", "data": risk_service.snapshot_equity(intraday=intraday)}


@router.get("/intraday-status")
def intraday_status():
    return {"code": 0, "msg": "ok", "data": risk_service.get_intraday_status()}


@router.get("/position-signals")
def position_signals():
    from app.services.position_signal_service import get_position_sell_signals
    return {"code": 0, "msg": "ok", "data": get_position_sell_signals()}


@router.post("/position-signals/push")
def position_signals_push():
    from app.services.position_signal_service import push_position_signals
    return {"code": 0, "msg": "ok", "data": push_position_signals()}


@router.get("/drawdown")
def drawdown(limit: int = 30):
    return {"code": 0, "msg": "ok", "data": risk_service.get_drawdown(limit=limit)}


# ---------------- 持仓集中度 ----------------

@router.get("/concentration")
def concentration():
    return {"code": 0, "msg": "ok", "data": risk_service.get_concentration()}


# ---------------- 交易计划执行跟踪 ----------------

@router.get("/plans")
def plans(status: str = ""):
    return {"code": 0, "msg": "ok", "data": risk_service.list_plans(status=status)}


@router.post("/plans")
def plan_create(
    code: str = Body(...),
    plan_date: str = Body(...),
    buy_logic: str = Body(""),
    entry_price: float = Body(None),
    stop_price: float = Body(None),
    target_price: float = Body(None),
    position_pct: float = Body(None),
):
    stock = risk_service.resolve_stock(code)
    if stock is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {code}")
    row = risk_service.create_plan(
        ts_code=stock["ts_code"], symbol=stock["symbol"], name=stock["name"],
        plan_date=plan_date, buy_logic=buy_logic, entry_price=entry_price,
        stop_price=stop_price, target_price=target_price, position_pct=position_pct,
    )
    return {"code": 0, "msg": "ok", "data": row}


@router.put("/plans/{plan_id}")
def plan_update(plan_id: int, fields: dict = Body(...)):
    row = risk_service.update_plan(plan_id, **fields)
    if row is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": row}


@router.delete("/plans/{plan_id}")
def plan_delete(plan_id: int):
    if not risk_service.delete_plan(plan_id):
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": {"id": plan_id}}


@router.post("/plans/{plan_id}/exec")
def plan_exec(plan_id: int, exec_date: str = Body(...), exec_price: float = Body(...)):
    row = risk_service.mark_executed(plan_id, exec_date, exec_price)
    if row is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": row}


@router.post("/plans/{plan_id}/close")
def plan_close(plan_id: int, exit_date: str = Body(...), exit_price: float = Body(...),
               exit_reason: str = Body("")):
    row = risk_service.mark_closed(plan_id, exit_date, exit_price, exit_reason)
    if row is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": row}


@router.post("/plans/{plan_id}/abandon")
def plan_abandon(plan_id: int, reason: str = Body("")):
    row = risk_service.mark_abandoned(plan_id, reason)
    if row is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": row}


@router.get("/plans/{plan_id}/review")
def plan_review(plan_id: int):
    row = risk_service.get_plan_review(plan_id)
    if row is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {"code": 0, "msg": "ok", "data": row}
