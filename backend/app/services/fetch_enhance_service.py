"""增强数据采集服务：新闻 / 财务 / 估值（供脚本与调度器共用）。

时效策略：
- 新闻：支持 full（初始全量）与 refresh（每日刷新已采股票 + 清理过期新闻）两种模式
- 财务/估值：季度/日度数据，upsert 天然支持增量更新（重复日期跳过）
"""
import datetime as dt

from app.collectors.enhance_adapter import EnhanceAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily
from app.models.stock import StockBasic
from app.services.ingest_enhance import upsert_financial, upsert_news, upsert_valuation

logger = get_logger("fetch_enhance", "data")

# 新闻保留天数（超过则清理）
NEWS_RETENTION_DAYS = 30


def _pending_stocks(limit: int, model) -> list:
    """获取待采集股票（跳过已有数据的，增量采集）。"""
    db = SessionLocal()
    try:
        done = {
            r[0]
            for r in db.query(model.ts_code).distinct().all()
        }
        stocks = (
            db.query(StockBasic)
            .filter(StockBasic.is_active == 1)
            .order_by(StockBasic.ts_code)
            .all()
        )
        pending = [s for s in stocks if s.ts_code not in done]
        return pending[:limit] if limit else pending
    finally:
        db.close()


def _all_active_stocks(limit: int = 0) -> list:
    """全部活跃股票（refresh 模式用）。"""
    db = SessionLocal()
    try:
        q = db.query(StockBasic).filter(StockBasic.is_active == 1).order_by(StockBasic.ts_code)
        return q.limit(limit).all() if limit else q.all()
    finally:
        db.close()


def _cleanup_old_news(retention_days: int = NEWS_RETENTION_DAYS) -> int:
    """清理超过保留天数的新闻。"""
    cutoff = (dt.date.today() - dt.timedelta(days=retention_days)).isoformat()
    db = SessionLocal()
    try:
        result = db.query(StockNews).filter(StockNews.publish_time < cutoff).delete()
        db.commit()
        if result:
            logger.info("清理过期新闻 %d 条（< %s）", result, cutoff)
        return result
    finally:
        db.close()


def update_news(limit: int = 100, refresh: bool = False) -> int:
    """采集新闻（含情感分析）。

    refresh=False：初始全量（跳过已采集股票）
    refresh=True：刷新已采集股票的最新新闻 + 清理过期（每日调度用）
    """
    if refresh:
        stocks = _all_active_stocks(limit=limit)
        logger.info("新闻刷新模式：处理 %d 只（含已采集）", len(stocks))
    else:
        stocks = _pending_stocks(limit, StockNews)
        if not stocks:
            logger.info("新闻：所有股票已采集（后续用 --refresh 更新）")
            return 0

    adapter = EnhanceAdapter()
    total = 0
    for stock in stocks:
        try:
            records = adapter.get_news(stock.symbol, stock.ts_code, limit=10)
            if records:
                db = SessionLocal()
                try:
                    n = upsert_news(db, records)
                    total += n
                finally:
                    db.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("新闻失败 %s: %s", stock.symbol, exc)

    if refresh:
        removed = _cleanup_old_news()
        logger.info("新闻刷新完成：%d 只，新增 %d 条，清理过期 %d 条", len(stocks), total, removed)
    else:
        remaining = len(_pending_stocks(0, StockNews))
        logger.info("新闻采集完成：%d 只，共 %d 条（剩余 %d 只未采）", len(stocks), total, remaining)
    return total


def update_financial(limit: int = 100, refresh: bool = False) -> int:
    """采集财务指标。

    refresh=False：初始全量（近3年，跳过已采股票）
    refresh=True：刷新已采股票（近1年，覆盖最新季度财报）
    """
    if refresh:
        stocks = _all_active_stocks(limit=limit)
        years = 1
        logger.info("财务刷新模式：处理 %d 只（近1年）", len(stocks))
    else:
        stocks = _pending_stocks(limit, FinancialMetric)
        years = 3
        if not stocks:
            logger.info("财务：所有股票已采集（后续用 --refresh 更新季度财报）")
            return 0

    adapter = EnhanceAdapter()
    total = 0
    for stock in stocks:
        try:
            records = adapter.get_financial(stock.symbol, stock.ts_code, years=years)
            if records:
                db = SessionLocal()
                try:
                    n = upsert_financial(db, records)
                    total += n
                finally:
                    db.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("财务失败 %s: %s", stock.symbol, exc)
    logger.info("财务采集完成：%d 只，共 %d 条", len(stocks), total)
    return total


def update_valuation(limit: int = 100, refresh: bool = False) -> int:
    """采集估值序列。

    refresh=False：初始全量（近三年，跳过已采股票）
    refresh=True：刷新已采股票（近一月增量，请求量减少 ~95%）
    """
    if refresh:
        stocks = _all_active_stocks(limit=limit)
        period = "近一月"
        logger.info("估值刷新模式：处理 %d 只（近一月增量）", len(stocks))
    else:
        stocks = _pending_stocks(limit, ValuationDaily)
        period = "近三年"
        if not stocks:
            logger.info("估值：所有股票已采集（后续用 --refresh 更新日度估值）")
            return 0

    adapter = EnhanceAdapter()
    total = 0
    for stock in stocks:
        try:
            records = adapter.get_valuation(stock.symbol, stock.ts_code, period=period)
            if records:
                db = SessionLocal()
                try:
                    n = upsert_valuation(db, records)
                    total += n
                finally:
                    db.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("估值失败 %s: %s", stock.symbol, exc)
    logger.info("估值采集完成：%d 只，共 %d 条", len(stocks), total)
    return total
