"""盘尾宝 API 路由（收盘前综合选股）。"""
import datetime as dt

from fastapi import APIRouter, Query

from app.core.cache import cache
from app.services.tail_service import _load_locked_result, compute_stats, run_tail_screen, run_tail_screen_history

router = APIRouter(prefix="/tail", tags=["tail"])


@router.get("/screen")
def screen(limit: int = 10, threshold: float = Query(70.0, ge=0, le=100),
           date: str = Query("", description="YYYY-MM-DD，默认今天；历史日期读取当日锁定结果")):
    """运行盘尾宝综合选股（手动触发）。threshold 提高=更严格（宁缺毋滥）。

    结果按日期缓存（当日快照），刷新页面秒开，不重复全市场扫描。
    历史日期读取当日锁定文件（保证是当天真实尾盘结果）。
    """
    date = date or dt.date.today().isoformat()
    today = dt.date.today().isoformat()
    cache_key = f"tail:screen:{date}:{limit}:{threshold}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    if date != today:
        locked = _load_locked_result(date)
        if locked is not None:
            cache.set(cache_key, locked, ttl_seconds=600)
            return {"code": 0, "msg": "ok", "data": locked, "cached": True}
        # 历史交易日无锁定结果 → 用当日收盘 K 线补生成（服务掉线兜底；非交易日直接 no_data）
        try:
            from app.utils.trade_calendar import is_trade_day

            if is_trade_day(date):
                # 与实时版本同样执行 70 硬门槛（宁缺毋滥，无结果显示为无）
                result = run_tail_screen_history(date=date, limit=limit, threshold=threshold)
                cache.set(cache_key, result, ttl_seconds=600)
                return {"code": 0, "msg": "ok", "data": result, "cached": False}
        except Exception as exc:  # noqa: BLE001
            from app.core.logging import get_logger

            get_logger("tail_router", "sys").warning("盘尾宝补生成失败 %s: %s", date, exc)
        return {
            "code": 0,
            "msg": "ok",
            "data": {
                "date": date,
                "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "is_trade_day": None,
                "status": "no_data",
                "reason": "该日期无盘尾宝数据（非交易日或当日服务未运行且收盘数据不可用）",
                "horizon": {"key": "short", "label": "短线", "advice": "盘尾宝为尾盘短线（1-5日）：14:30 综合选股，收盘前布局，严格止损，不过度持股。"},
                "scanned": 0,
                "qualified": 0,
                "results": [],
                "position": None,
            },
            "cached": False,
        }
    try:
        result = run_tail_screen(limit=limit, threshold=threshold)
        cache.set(cache_key, result, ttl_seconds=300)  # 缓存 5 分钟
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"盘尾宝运行失败: {exc}", "data": None}


@router.get("/stats")
def stats(days: int = 30):
    """盘尾宝历史胜率统计（验证选股能力）。"""
    try:
        return {"code": 0, "msg": "ok", "data": compute_stats(days=days)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"胜率统计失败: {exc}", "data": None}
