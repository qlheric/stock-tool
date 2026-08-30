"""P1 市场结构 API 路由：龙虎榜 / 概念热度 / 北向资金 / 连板梯队。"""
from fastapi import APIRouter

from app.services.market_struct_service import (
    get_concepts,
    get_ladder,
    get_lhb,
    get_lhb_stats,
    get_north,
    get_ths_hot,
    get_zt_pools,
)

router = APIRouter(prefix="/market-struct", tags=["market-struct"])


@router.get("/lhb")
def lhb(days: int = 5):
    return {"code": 0, "msg": "ok", "data": get_lhb(days=days)}


@router.get("/lhb-stats")
def lhb_stats(days: int = 60):
    return {"code": 0, "msg": "ok", "data": get_lhb_stats(days=days)}


@router.get("/concepts")
def concepts():
    return {"code": 0, "msg": "ok", "data": get_concepts()}


@router.get("/north")
def north(days: int = 60):
    return {"code": 0, "msg": "ok", "data": get_north(days=days)}


@router.get("/ladder")
def ladder():
    return {"code": 0, "msg": "ok", "data": get_ladder()}


@router.get("/zt-pools")
def zt_pools(date: str = ""):
    return {"code": 0, "msg": "ok", "data": get_zt_pools(date or None)}


@router.get("/ths-hot")
def ths_hot():
    return {"code": 0, "msg": "ok", "data": get_ths_hot()}
