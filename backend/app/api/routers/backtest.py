"""回测 API 路由。"""
from typing import Optional

from fastapi import APIRouter, Body

from app.services.backtest_service import run_backtest
from app.services.stock_service import resolve_ts_code

router = APIRouter(prefix="/backtest", tags=["backtest"])


@router.post("/run")
def run(
    code: str = Body(...),
    conditions: list[str] = Body(...),
    start_date: Optional[str] = Body(None),
    end_date: Optional[str] = Body(None),
    stop_loss: float = Body(0.08),
    max_hold_days: int = Body(20),
):
    """运行策略回测。conditions 为条件名列表（如 ma_bullish/macd_golden_cross）。"""
    ts_code = resolve_ts_code(code)
    if ts_code is None:
        return {"code": 404, "msg": f"未找到股票 {code}", "data": None}
    try:
        result = run_backtest(
            ts_code=ts_code,
            conditions=conditions,
            start_date=start_date or "",
            end_date=end_date or "",
            stop_loss=stop_loss,
            max_hold_days=max_hold_days,
        )
        if "error" in result:
            return {"code": 400, "msg": result["error"], "data": None}
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"回测失败: {exc}", "data": None}
