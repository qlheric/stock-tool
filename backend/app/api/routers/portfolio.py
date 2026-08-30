"""组合级回测 API 路由。"""
from fastapi import APIRouter

from app.services.portfolio_backtest_service import portfolio_backtest

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get("/backtest")
def backtest(source: str = "tail", days: int = 90):
    """组合级回测（基于选股历史 + 市场环境分档）。source: tail/morning/dragon"""
    try:
        result = portfolio_backtest(source=source, days=days)
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"组合回测失败: {exc}", "data": None}
