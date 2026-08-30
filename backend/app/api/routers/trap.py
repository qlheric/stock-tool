"""P2 个股排雷 API 路由：财务暴雷 / 限售解禁 / 股权质押。"""
from fastapi import APIRouter, HTTPException

from app.services.finance_risk_service import scan_finance_risk
from app.services.pledge_service import get_pledge_profile, get_pledge_warnings, get_stock_pledge
from app.services.unlock_service import get_stock_unlocks, get_unlock_warnings

router = APIRouter(prefix="/trap", tags=["trap"])


@router.get("/finance")
def finance(limit: int = 30):
    return {"code": 0, "msg": "ok", "data": scan_finance_risk(limit=limit)}


@router.get("/unlock")
def unlock(days: int = 30):
    return {"code": 0, "msg": "ok", "data": get_unlock_warnings(days=days)}


@router.get("/unlock/{symbol}")
def unlock_stock(symbol: str):
    return {"code": 0, "msg": "ok", "data": get_stock_unlocks(symbol)}


@router.get("/pledge")
def pledge():
    data = get_pledge_warnings()
    profile = get_pledge_profile()
    return {"code": 0, "msg": "ok", "data": {**data, "profile": profile}}


@router.get("/pledge/{symbol}")
def pledge_stock(symbol: str):
    data = get_stock_pledge(symbol)
    if not data.get("ratio") and not data.get("details"):
        raise HTTPException(status_code=404, detail=f"未找到 {symbol} 的质押数据")
    return {"code": 0, "msg": "ok", "data": data}
