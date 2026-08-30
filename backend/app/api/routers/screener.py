"""选股器 API 路由。"""
from typing import Optional

from fastapi import APIRouter, Body, Query

from app.services.screener_service import STRATEGY_LIST, list_industries, run_industry_screener, run_screener

router = APIRouter(prefix="/screener", tags=["screener"])


@router.get("/strategies")
def strategies():
    """内置策略列表。"""
    return {"code": 0, "msg": "ok", "data": STRATEGY_LIST}


@router.post("/run")
def run(
    strategy_id: Optional[str] = Body(None),
    conditions: Optional[list[str]] = Body(None),
    limit: int = Body(50),
):
    """运行选股器。strategy_id 或 conditions 二选一。"""
    try:
        result = run_screener(strategy_id=strategy_id or "", conditions=conditions, limit=limit)
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"选股失败: {exc}", "data": None}


@router.get("/industries")
def industries():
    """行业列表（新浪行业分类）：成分股数（有指标/活跃/非ST）按数量降序。"""
    try:
        return {"code": 0, "msg": "ok", "data": list_industries()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"行业列表失败: {exc}", "data": None}


@router.get("/industry")
def industry(industry: str = Query(..., description="行业名"), limit: int = Query(10, ge=1, le=20)):
    """行业精选：行业内满足"获胜潜质"条件的股票（趋势+量能+突破，拒绝追高炒作）。"""
    try:
        return {"code": 0, "msg": "ok", "data": run_industry_screener(industry, limit=limit)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"行业选股失败: {exc}", "data": None}
