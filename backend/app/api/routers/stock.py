"""个股分析 API 路由。"""
from fastapi import APIRouter, HTTPException, Query

from app.services.stock_service import get_analysis, resolve_ts_code, search_stocks

router = APIRouter(prefix="/stock", tags=["stock"])


@router.get("/search")
def search(q: str = Query(..., min_length=1, max_length=20)):
    """搜索股票（代码前缀或名称模糊）。"""
    try:
        return {"code": 0, "msg": "ok", "data": search_stocks(q)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"搜索失败: {exc}", "data": []}


@router.get("/{code}/analysis")
def analysis(code: str):
    """个股全景分析：基础信息 + K线 + 指标 + 资金。code 为 6 位代码。"""
    ts_code = resolve_ts_code(code)
    if ts_code is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {code}")
    # TTL 缓存：analysis 计算约 7s（K线/指标/趋势/资金全量），盘中 15s / 盘外 10min；
    # 盘中现价跳动由前端 2s 实时滚动覆盖，无需高频重算
    from app.core.cache import cache, realtime_ttl

    cache_key = f"stock:analysis:{ts_code}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached}
    try:
        result = get_analysis(ts_code)
        if result.get("stock") is None:
            raise HTTPException(status_code=404, detail=f"未找到股票 {code}")
        cache.set(cache_key, result, realtime_ttl())
        return {"code": 0, "msg": "ok", "data": result}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"数据源失败: {exc}", "data": None}
