"""指数 API 路由：指数 K 线。"""
from fastapi import APIRouter, HTTPException

from app.services.index_service import get_index_kline, index_info

router = APIRouter(prefix="/index", tags=["index"])


@router.get("/{code}/kline")
def index_kline(code: str, days: int = 250, period: str = "daily"):
    """指数 K 线（新浪）。code 为 6 位（000001 上证 / 399001 深成 等）。
    period: daily / weekly / monthly。附带 MA/MACD/KDJ/RSI/BOLL 等指标。"""
    if period not in ("daily", "weekly", "monthly"):
        raise HTTPException(status_code=400, detail=f"不支持的周期 {period}")
    info = index_info(code)
    if info is None:
        raise HTTPException(status_code=404, detail=f"未知指数 {code}")
    try:
        result = get_index_kline(code, days=days, period=period)
        if result is None:
            raise HTTPException(status_code=404, detail=f"指数 {code} 无数据")
        return {"code": 0, "msg": "ok", "data": result}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"指数数据获取失败: {exc}", "data": None}
