"""预警 API 路由：规则 CRUD + 触发记录 + 手动扫描。"""
import json

from fastapi import APIRouter, Body, HTTPException

from app.services import alert_service
from app.services.stock_service import resolve_ts_code

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("/rules")
def list_rules():
    return {"code": 0, "msg": "ok", "data": alert_service.list_rules()}


@router.post("/rules")
def create_rule(
    ts_code: str = Body(...),
    name: str = Body(""),
    cond_type: str = Body(...),
    params: dict = Body({}),
    channels: list[str] = Body(["inapp"]),
    cooldown_minutes: int = Body(30),
):
    """创建预警规则。cond_type: price/indicator/fund。"""
    resolved = resolve_ts_code(ts_code)
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {ts_code}")
    symbol = resolved.split(".")[0]
    rule = alert_service.create_rule(
        ts_code=resolved, symbol=symbol, name=name, cond_type=cond_type,
        params=params, channels=channels, cooldown_minutes=cooldown_minutes,
    )
    return {"code": 0, "msg": "ok", "data": {"id": rule.id}}


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: dict = Body(...)):
    """更新规则（可传部分字段：name/params/channels/enabled/cooldown_minutes）。"""
    updated = alert_service.update_rule(rule_id, **body)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"规则 {rule_id} 不存在")
    return {"code": 0, "msg": "ok", "data": updated}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int):
    ok = alert_service.delete_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"规则 {rule_id} 不存在")
    return {"code": 0, "msg": "ok", "data": None}


@router.get("/records")
def list_records(limit: int = 50):
    return {"code": 0, "msg": "ok", "data": alert_service.list_records(limit=limit)}


@router.post("/scan")
def scan():
    """手动触发一次预警扫描（调试用）。"""
    result = alert_service.check_alerts()
    return {"code": 0, "msg": "ok", "data": result}
