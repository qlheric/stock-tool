"""P1 市场结构数据采集更新（定时任务入口，也可手动/脚本回补）。"""
import datetime as dt

from app.collectors.market_struct_adapter import MarketStructAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.ingest_market_struct import (
    backfill_lhb_rets,
    upsert_concept_daily,
    upsert_concept_events,
    upsert_lhb_institutions,
    upsert_lhb_seats,
    upsert_lhb_stocks,
    upsert_north_flow,
)

logger = get_logger("fetch_market_struct", "data")


def update_lhb(days: int = 10) -> dict:
    """龙虎榜：个股详情 + 机构买卖 + 活跃营业部（最近 N 天）。"""
    adapter = MarketStructAdapter()
    end = dt.date.today().strftime("%Y%m%d")
    start = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y%m%d")
    db = SessionLocal()
    try:
        details = adapter.get_lhb_details(start, end)
        n_stock = upsert_lhb_stocks(db, details)
        n_ret = backfill_lhb_rets(db, details)
        institutions = adapter.get_lhb_institutions(start, end)
        n_jg = upsert_lhb_institutions(db, institutions)
        seats = adapter.get_lhb_seats(start, end)
        n_seat = upsert_lhb_seats(db, seats)
        logger.info("龙虎榜入库: 个股 %d / 机构 %d / 席位 %d / 回填N日 %d", n_stock, n_jg, n_seat, n_ret)
        return {"lhb_stocks": n_stock, "lhb_institutions": n_jg, "lhb_seats": n_seat, "lhb_ret_backfill": n_ret}
    finally:
        db.close()


def update_north_history() -> int:
    """北向资金历史日度（全量拉取，幂等增量）。"""
    adapter = MarketStructAdapter()
    records = adapter.get_north_history()
    db = SessionLocal()
    try:
        n = upsert_north_flow(db, records)
        logger.info("北向历史入库: %d 行", n)
        return n
    finally:
        db.close()


def update_concepts(backfill_days: int = 45, include_index: bool = True) -> dict:
    """概念题材：概览事件 + 逐概念指数日线（热度榜数据源）。

    include_index=False 时只更新事件（快速路径）。
    概念指数接口为逐概念请求（375 个），耗时约 2-4 分钟，仅建议盘后执行。
    """
    adapter = MarketStructAdapter()
    db = SessionLocal()
    try:
        events = adapter.get_concept_events()
        n_event = upsert_concept_events(db, events)

        if not include_index:
            return {"concept_events": n_event, "concept_rows": 0, "failed": 0}

        concepts = adapter.get_concept_list()
        start = (dt.date.today() - dt.timedelta(days=backfill_days)).strftime("%Y%m%d")
        total = 0
        failed = 0
        for c in concepts:
            if not c["name"]:
                continue
            try:
                rows = adapter.get_concept_index(c["name"], start)
                for r in rows:
                    r["concept_code"] = c["code"]
                    r["concept_name"] = c["name"]
                total += upsert_concept_daily(db, rows)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.warning("概念指数获取失败 %s: %s", c["name"], exc)
        logger.info("概念入库: 事件 %d / 日线 %d 行 / 失败 %d", n_event, total, failed)
        return {"concept_events": n_event, "concept_rows": total, "failed": failed}
    finally:
        db.close()


def update_market_struct() -> dict:
    """一站式更新（定时任务 16:20 调用）。"""
    result: dict = {}
    for name, fn in (
        ("龙虎榜", lambda: update_lhb(days=10)),
        ("北向", lambda: update_north_history()),
        ("概念", lambda: update_concepts(backfill_days=45)),
    ):
        try:
            result[name] = fn()
        except Exception as exc:  # noqa: BLE001
            logger.exception("%s 更新失败: %s", name, exc)
            result[name] = {"error": str(exc)}
    return result
