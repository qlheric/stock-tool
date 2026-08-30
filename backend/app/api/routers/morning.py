"""早盘宝 API 路由。"""
import datetime as dt

from fastapi import APIRouter, Query

from app.core.cache import cache
from app.services.morning_service import (
    _load_locked_result,
    compute_stats,
    run_morning_screen,
    update_day_performance,
)

router = APIRouter(prefix="/morning", tags=["morning"])


@router.get("/screen")
def screen(limit: int = 10, date: str = Query("", description="YYYY-MM-DD，默认今天；历史日期读取当日锁定结果")):
    """运行早盘宝竞价选股（手动触发）。结果按日期缓存；历史日期读取当日锁定文件。"""
    date = date or dt.date.today().isoformat()
    today = dt.date.today().isoformat()
    cache_key = f"morning:screen:{date}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    # 历史日期：读当日锁定文件（保证是当天真实盘前结果，不用今天数据冒充）
    if date != today:
        locked = _load_locked_result(date)
        if locked is not None:
            cache.set(cache_key, locked, ttl_seconds=600)
            return {"code": 0, "msg": "ok", "data": locked, "cached": True}
        return {
            "code": 0,
            "msg": "ok",
            "data": {
                "date": date,
                "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "is_trade_day": None,
                "status": "no_data",
                "reason": "该日期无早盘宝数据（非交易日或当日服务未运行）",
                "horizon": {"key": "short", "label": "短线", "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。"},
                "scanned": 0,
                "qualified": 0,
                "preliminary_count": 0,
                "results": [],
                "suggestion_dist": {},
            },
            "cached": False,
        }
    try:
        result = run_morning_screen(limit=limit)
        cache.set(cache_key, result, ttl_seconds=300)
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"早盘宝运行失败: {exc}", "data": None}


@router.get("/day")
def day():
    """当日早盘宝选股收盘表现（15:00 自动统计，也可手动刷新）。"""
    try:
        return {"code": 0, "msg": "ok", "data": update_day_performance()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"当日统计失败: {exc}", "data": None}


@router.get("/stats")
def stats(days: int = 60):
    """早盘宝历史胜率（按因子能力维度）。"""
    try:
        return {"code": 0, "msg": "ok", "data": compute_stats(days=days)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"胜率统计失败: {exc}", "data": None}
