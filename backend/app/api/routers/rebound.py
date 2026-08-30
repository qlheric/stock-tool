"""龙头超跌反弹战法 API 路由（历史主升认证超跌反弹）。"""
import datetime as dt

from fastapi import APIRouter

from app.core.cache import cache
from app.services.rebound_service import run_rebound

router = APIRouter(prefix="/rebound", tags=["rebound"])


@router.get("/screen")
def screen(limit: int = 10):
    """运行龙头超跌反弹战法：主升认证 → 主升结束 → 急跌加速 → 买点 → 风控。结果按日期缓存。"""
    cache_key = f"rebound:screen:{dt.date.today().isoformat()}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    try:
        result = run_rebound(limit=limit)
        cache.set(cache_key, result, ttl_seconds=600)
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"龙头超跌反弹运行失败: {exc}", "data": None}
