"""P1 市场结构数据采集更新（定时任务入口，也可手动/脚本回补）。"""
import datetime as dt
import time

from sqlalchemy import func, select

from app.collectors.market_struct_adapter import MarketStructAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.market_struct import ConceptDaily
from app.services.concept_service import (
    COVERAGE_ABS_FLOOR_DAILY,
    coverage_check_applicable,
    warn_if_undercovered,
)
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
        pending = [c for c in concepts if c["name"]]
        # 2026-12-25：同花顺概念指数批量接口会「间歇性空返回」（akshare 把空帧赋 12 列 → ValueError
        # Length mismatch…），单次调用常成功。⇒ 失败的概念冷却 20s/45s 后**再来一轮**（最多 3 轮），
        # 别让一轮限流就把整批 364 个概念丢光；冷却 75s/150s（要大于熔断 60s 窗口）。
        for round_no in range(3):
            still = []
            for c in pending:
                try:
                    rows = adapter.get_concept_index(c["name"], start)
                    for r in rows:
                        r["concept_code"] = c["code"]
                        r["concept_name"] = c["name"]
                    total += upsert_concept_daily(db, rows)
                except Exception as exc:  # noqa: BLE001
                    still.append(c)
                    if round_no == 2:
                        logger.warning("概念指数获取失败 %s: %s", c["name"], exc)
            pending = still
            if not pending:
                break
            if round_no < 2:
                # 熔断窗口 60s：冷却必须 > 60s，否则重试时熔断仍开着（12-25 22:16 实测 20s/45s 全失败）
                wait_s = 75 if round_no == 0 else 150
                logger.info("概念指数第 %d 轮后仍失败 %d 个 ⇒ 冷却 %ds 后再试", round_no + 1, len(pending), wait_s)
                time.sleep(wait_s)
        failed = len(pending)
        logger.info("概念入库: 事件 %d / 日线 %d 行 / 失败 %d", n_event, total, failed)
        # 「部分缺失」显式告警（同 `20260925-2240` §三.3 判据，作用于概念指数日线覆盖）。
        # 立据：09-24 本链 `日线 402 行 / 失败 0` **照旧绿**，而当日只落了 35/375 个概念
        # （覆盖率 9%）⇒ 「失败 0」量的是异常数、量不到「覆盖掉了一半」。
        today = dt.date.today().isoformat()
        n_today = db.execute(
            select(func.count(func.distinct(ConceptDaily.concept_code)))
            .where(ConceptDaily.trade_date == today)
        ).scalar() or 0
        if coverage_check_applicable(today):
            # 2026-12-11（b26）：push=False —— 与 21:00 的概念板块告警是同一条链，
            # 只让 21:00 推送一条，这里只留 ERROR 日志（避免一天两条重复告警）。
            warn_if_undercovered(db, ConceptDaily, today, int(n_today), "ths",
                                 label="概念指数日线", floor=COVERAGE_ABS_FLOOR_DAILY,
                                 push=False)
        else:
            logger.info("非交易日（%s），跳过概念指数覆盖判据", today)
        return {"concept_events": n_event, "concept_rows": total, "failed": failed,
                "concept_covered_today": int(n_today)}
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
