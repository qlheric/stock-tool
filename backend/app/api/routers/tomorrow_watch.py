"""明日关注 API 路由（多源组合，随每日复盘更新）。"""
import datetime as dt

from fastapi import APIRouter, Query

from app.core.cache import cache
from app.services.tomorrow_watch_service import build_tomorrow_watch, compute_watch_stats

router = APIRouter(prefix="/watch-tomorrow", tags=["watch-tomorrow"])


@router.get("/screen")
def screen(limit: int = 10, date: str = Query("", description="YYYY-MM-DD，默认今天")):
    """生成明日关注（趋势组+反转组+动能组）。历史日期读 watch_pick 落库记录或补生成。"""
    date = date or dt.date.today().isoformat()
    cache_key = f"watch-tomorrow:{date}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    try:
        result = build_tomorrow_watch(limit=limit, date=date)
        cache.set(cache_key, result, ttl_seconds=600)
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"明日关注生成失败: {exc}", "data": None}


@router.get("/stats")
def stats(days: int = 60):
    """明日关注胜率统计（按来源组，验证各组观察价值）。"""
    try:
        return {"code": 0, "msg": "ok", "data": compute_watch_stats(days=days)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"明日关注统计失败: {exc}", "data": None}
