"""市场资金概览 API 路由。"""
from fastapi import APIRouter

from app.services.fund_overview_service import get_fund_overview

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/fund-overview")
def fund_overview():
    """当日资金概览：全市场主力净流入 + 流入/流出家数 + 行业 TOP。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_fund_overview()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"资金概览失败: {exc}", "data": None}
