"""A 股交易日历工具（数据源：新浪，经 akshare）。

缓存于模块级，进程内只拉一次。
"""
import datetime as dt
import functools

import akshare as ak

from app.collectors.base import retry
from app.core.logging import get_logger

logger = get_logger("trade_calendar", "data")


@retry(max_tries=3)
def _load(day: str) -> set[str]:
    try:
        df = ak.tool_trade_date_hist_sina()
        dates = {str(d)[:10] for d in df["trade_date"] if str(d)[:10] <= day}
        logger.info("交易日历加载完成，共 %d 个交易日（截止 %s）", len(dates), day)
        return dates
    except Exception as exc:  # noqa: BLE001
        # 新浪源失败 → Tushare 兜底（2026-08-29 D9：免费档 trade_cal 实测可用）
        logger.warning("新浪交易日历失败，切 Tushare 兜底: %s", exc)
        from app.collectors.tushare_adapter import TushareAdapter

        ad = TushareAdapter()
        if not ad.available:
            raise
        dates = set(ad.trade_cal("19901201", day))
        logger.info("Tushare 兜底日历加载完成，共 %d 个交易日（截止 %s）", len(dates), day)
        return dates


@functools.lru_cache(maxsize=2)
def get_trade_calendar(day: str | None = None) -> set[str]:
    """全量历史交易日（YYYY-MM-DD 集合，截止指定日期）。

    修复：按 day 作为缓存 key，服务跨天运行后自动重载新一天的日历，
    避免 lru_cache 冻结在进程启动当天导致 is_trade_day 恒 False、
    所有交易日任务静默跳过。
    """
    return _load(day or dt.date.today().isoformat())


def is_trade_day(date: str | None = None) -> bool:
    """判断某天（默认今天）是否为交易日。"""
    d = date or dt.date.today().isoformat()
    return d in get_trade_calendar(d)


def last_trade_day() -> str:
    """最近一个交易日（<= 今天）。"""
    cal = get_trade_calendar()
    today = dt.date.today().isoformat()
    valid = sorted(d for d in cal if d <= today)
    return valid[-1] if valid else today


@retry(max_tries=3)
def _load_full() -> set[str]:
    """全量交易日历（含未来日期，供"下一交易日"查询）。"""
    df = ak.tool_trade_date_hist_sina()
    return {str(d)[:10] for d in df["trade_date"]}


@functools.lru_cache(maxsize=2)
def get_trade_calendar_future() -> set[str]:
    """全量交易日历（含未来）。独立缓存，避免影响 is_trade_day 的按天缓存语义。"""
    return _load_full()


def next_trade_day() -> str:
    """下一个交易日（> 今天）；日历无未来数据时顺延跳过周末估算。"""
    today = dt.date.today().isoformat()
    try:
        cal = get_trade_calendar_future()
        future = sorted(d for d in cal if d > today)
        if future:
            return future[0]
    except Exception as exc:  # noqa: BLE001
        logger.warning("下一交易日查询失败，退化为顺延估算: %s", exc)
    d = dt.date.today() + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()
