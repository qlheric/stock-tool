"""股票交易属性工具：上市天数判断（识别次新股/上市初期）。

用途：新股上市初期（首日无涨跌停、前5日无涨跌停的科创/创业）波动异常，
技术指标和趋势判断应识别这类股票，避免把上市初期暴涨误判为趋势。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.stock import StockBasic

# 次新股阈值：上市不足 N 个自然日
NEW_STOCK_DAYS = 60
# 上市初期（前 5 个交易日无涨跌幅限制的科创/创业，主板新股前若干日也有限制差异）
EARLY_DAYS = 10


def listing_days(ts_code: str) -> int | None:
    """返回上市至今的自然日数（None=未知）。"""
    db = SessionLocal()
    try:
        row = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        if row is None or not row.list_date:
            return None
        try:
            ld = dt.date.fromisoformat(row.list_date)
        except ValueError:
            # 兼容 YYYYMMDD（Tushare 原生 8 位）；仍失败才按未知处理
            s = str(row.list_date).strip().replace("-", "")
            if len(s) == 8 and s.isdigit():
                ld = dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
            else:
                return None
        return (dt.date.today() - ld).days
    finally:
        db.close()


def is_new_stock(ts_code: str, days: int = NEW_STOCK_DAYS) -> bool:
    """是否次新股（上市不足 days 天）。"""
    d = listing_days(ts_code)
    return d is not None and d <= days


def is_early_stage(ts_code: str, days: int = EARLY_DAYS) -> bool:
    """是否上市初期（前若干交易日，波动无涨跌停限制）。"""
    d = listing_days(ts_code)
    return d is not None and d <= days


def new_stock_symbols(days: int = NEW_STOCK_DAYS) -> set[str]:
    """预加载次新股 symbol 集合（供快照循环批量过滤）。

    实现：用指标历史条数判断（上市初期指标不足，趋势不可靠）。
    因 StockBasic.list_date 可能缺失，改从 indicator_daily 分组计数，
    指标条数 < days 视为次新股/数据不足。
    """
    from sqlalchemy import func

    from app.models.indicator import IndicatorDaily

    db = SessionLocal()
    try:
        rows = db.execute(
            select(IndicatorDaily.ts_code, func.count())
            .group_by(IndicatorDaily.ts_code)
            .having(func.count() < days)
        ).all()
        # ts_code -> symbol（去掉 .SH/.SZ/.BJ 后缀）
        out: set[str] = set()
        for ts_code, _ in rows:
            sym = ts_code.split(".")[0]
            out.add(sym)
        return out
    finally:
        db.close()
