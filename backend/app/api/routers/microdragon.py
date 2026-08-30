"""微龙战法 API 路由（产业研究视角精选）。"""
import datetime as dt

from fastapi import APIRouter

from app.core.cache import cache
from app.services.microdragon_service import run_micro_dragon

router = APIRouter(prefix="/microdragon", tags=["microdragon"])


@router.get("/screen")
def screen(limit: int = 10):
    """运行微龙战法：市值漏斗 → 财务拐点 → 低关注度 → 信号确认。结果按日期缓存。"""
    cache_key = f"microdragon:screen:{dt.date.today().isoformat()}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    try:
        result = run_micro_dragon(limit=limit)
        cache.set(cache_key, result, ttl_seconds=600)  # 微龙计算慢，缓存更久
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"微龙战法运行失败: {exc}", "data": None}
