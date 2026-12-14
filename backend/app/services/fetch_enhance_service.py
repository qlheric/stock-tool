"""增强数据采集服务：新闻 / 财务 / 估值（供脚本与调度器共用）。

时效策略：
- 新闻：支持 full（初始全量）与 refresh（每日刷新已采股票 + 清理过期新闻）两种模式
- 财务/估值：季度/日度数据，upsert 天然支持增量更新（重复日期跳过）
"""
import datetime as dt
import json
import os
from pathlib import Path

from sqlalchemy import distinct, func, select

from app.collectors.base import CircuitOpenError
from app.collectors.enhance_adapter import EnhanceAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily
from app.models.stock import StockBasic
from app.services.ingest_enhance import (
    VALUATION_CUTOVER_DATE,
    upsert_financial,
    upsert_news,
    upsert_valuation,
)
from app.utils.trade_calendar import is_trade_day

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


def _rotating_stocks(limit: int, model) -> list:
    """refresh 模式取数：按「该股在 model 表中的最大 id」升序取前 N 只 ⇒ **轮转游标**。

    2026-09-16 修缺陷（派单 20260916-1155 ④）：原 `_all_active_stocks(limit)` 是
    `ORDER BY ts_code LIMIT n` ⇒ **钉死 ts_code 最小的前 N 只、无轮转**，全市场永远轮不到。
    实测：`valuation_daily` 自 2026-08-15 起逐日 `COUNT(DISTINCT ts_code)` 恒 = 100
    （库内共 5,543 只）——5,443 只从换形态那天起再没拿到过新估值。

    修法（无新增状态表）：用**数据自身**当游标 —— 从没采过的（`MAX(id)` 为 NULL）
    排最前，其次是「最久没更新」的。采完一批，它们的 `MAX(id)` 变大，下轮自然排到队尾，
    轮完全市场后自动从头开始，天然幂等且不需持久化游标。
    """
    db = SessionLocal()
    try:
        sub = (
            db.query(model.ts_code.label("ts_code"), func.max(model.id).label("mid"))
            .group_by(model.ts_code)
            .subquery()
        )
        q = (
            db.query(StockBasic)
            .outerjoin(sub, sub.c.ts_code == StockBasic.ts_code)
            .filter(StockBasic.is_active == 1)
            # coalesce(NULL, 0)：未采过（0）优先；其后按 id 升序 = 最久未更新优先
            .order_by(func.coalesce(sub.c.mid, 0).asc(), StockBasic.ts_code.asc())
        )
        return q.limit(limit).all() if limit else q.all()
    finally:
        db.close()


# ---------------- 新闻轮转游标（ts_code 分片推进） ----------------
#
# 2026-09-17 修 P1（派单 20260917-1205 §三②）：
# `_rotating_stocks` 用「数据自身」当游标（`coalesce(MAX(id),0)` 升序），其**前提是
# "取数成功会写行"**。而新闻源自 2026-09-12 起 100% 失败、失败**不写行** ⇒ `MAX(id)` 恒不变
# ⇒ 游标被坏头**永久钉死**（实测钉在 `000822`，300 只覆盖连续 6 天 = 全市场 94.6% 从未采到）。
#
# 修法（派单建议的「按 ts_code 分片推进」）：游标 = **持久化 offset**，只表示"上一轮处理到哪"，
# **与「是否采到行」完全解耦** ⇒ 任何持续性数据源故障都无法卡死轮转（每轮必前进，18.5 天转完
# 全市场 5,564 只）。取数时**立即持久化**下一轮 offset（而非等本轮结束）：即便本轮中途崩溃
# 或整批失败，游标也已前进，绝不重复啃同一个坏头。
#
# 注：`refresh=False`（初始全量）仍走 `_pending_stocks`，新股首次采集不受影响。
_NEWS_CURSOR_FILE = Path(__file__).resolve().parents[3] / "data" / "cursor" / "news_rotate.json"
# 财务腿游标（2026-10-20 派单 20261020-2224）：同新闻腿模式。
# 原 `_rotating_stocks` 以「数据自身 MAX(id)」当游标，前提是「取数成功会写行」；财务季度数据
# 采回的 6 个报告期常已全部入库 ⇒ 新增 0 行、MAX(id) 不变 ⇒ 已完成 Q2 的股票永久占据队首
# ⇒ Q1 滞留 3,806 只按每日实际推进 ~16 只需约 238 天（实测见 R546 通报）。
# 持久化 offset 只表示「上一轮处理到哪」，与是否采到行完全解耦 ⇒ 每轮必前进。
_FIN_CURSOR_FILE = Path(__file__).resolve().parents[3] / "data" / "cursor" / "financial_rotate.json"


def _load_offset(cursor_file: Path) -> int:
    """读轮转 offset；文件缺失/损坏一律回落 0（不抛异常，游标坏不该阻断采集）。"""
    try:
        raw = json.loads(cursor_file.read_text(encoding="utf-8"))
        return max(0, int(raw["offset"]))
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _save_offset(cursor_file: Path, offset: int, batch_size: int) -> None:
    """原子写 offset（临时文件 + `os.replace`），防断电/被杀留半截 JSON。"""
    cursor_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "offset": int(offset),
        "batch_size": int(batch_size),
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    tmp = cursor_file.with_name(cursor_file.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cursor_file)


def _rotate_batch(limit: int, cursor_file: Path) -> list:
    """按 `ts_code` 升序分片取一批待刷新股票，**取数即推进并持久化游标**。

    到末尾自动回绕到 0（从头再轮）。返回值 = 本批股票（可能不足 `limit`，即最后一小批）。
    """
    if limit <= 0:
        return []
    db = SessionLocal()
    try:
        stocks = (
            db.query(StockBasic)
            .filter(StockBasic.is_active == 1)
            .order_by(StockBasic.ts_code.asc())
            .all()
        )
    finally:
        db.close()
    total = len(stocks)
    if not total:
        return []
    off = _load_offset(cursor_file) % total
    end = off + limit
    batch = stocks[off:end]
    _save_offset(cursor_file, 0 if end >= total else end, len(batch))
    return batch


def _news_rotate_batch(limit: int) -> list:
    """新闻腿轮转取批（保留原调用点）。"""
    return _rotate_batch(limit, _NEWS_CURSOR_FILE)


def _fin_rotate_batch(limit: int) -> list:
    """财务腿轮转取批：持久化 offset（`data/cursor/financial_rotate.json`）。"""
    return _rotate_batch(limit, _FIN_CURSOR_FILE)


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


def _emit_yield(msg: str, total: int, fetched: int) -> None:
    """零产出分级（派单 20260917-1205 §三③ + DSH 12:13:36 补正）。

    「任务成功但零产出」有两种，**必须分开**，否则要么漏报故障、要么天天假警报：
      · `fetched == 0`（上游一条都没返回）⇒ **ERROR** —— 真故障（接口静默返回空，09-12 那次即此形）
      · `fetched > 0 且 total == 0`（返回了、但记录均已在库）⇒ **INFO** —— 正常，确无新增
      · **非交易日**且 `total == 0` ⇒ 消息追加「非交易日，0 行属预期」，**不制造假警报**
        （DSH 补正原话：非交易日 0 行是正常的，不要制造假警报）—— 语义同 v1.8.4②「兜底值伪装成正确值」。
    依据（本轮实测，只读探针）：财务步 09-12~15 连续 4 天「100 只 / 0 条」，探针实测**接口正常返回
    6 条/只、但报告期均已在库** ⇒ 若照「N=0 一律 ERROR」字面执行会**每天假警报**。⇒ 本函数即该张力的落地方案。
    """
    if total > 0:
        logger.info(msg)
    elif not is_trade_day():
        logger.info(msg + " ⇒ 非交易日，0 行属预期")
    elif fetched == 0:
        logger.error(msg + " ⇒ 零产出（上游未返回任何记录）")
    else:
        logger.info(msg + " ⇒ 无新增（返回 %d 条均已入库）" % fetched)


def update_news(limit: int = 100, refresh: bool = False) -> int:
    """采集新闻（含情感分析）。

    refresh=False：初始全量（跳过已采集股票）
    refresh=True：轮转刷新（`ts_code` 分片游标）+ 清理过期（每日调度用）
    """
    if refresh:
        stocks = _news_rotate_batch(limit)
        logger.info("新闻刷新模式：轮转取 %d 只（ts_code 分片游标 `%s`）", len(stocks), _NEWS_CURSOR_FILE)
    else:
        stocks = _pending_stocks(limit, StockNews)
        if not stocks:
            logger.info("新闻：所有股票已采集（后续用 --refresh 更新）")
            return 0

    adapter = EnhanceAdapter()
    total = 0
    failed = 0
    fetched = 0
    processed = 0
    aborted = False
    for idx, stock in enumerate(stocks, 1):
        processed = idx
        try:
            records = adapter.get_news(stock.symbol, stock.ts_code, limit=10)
            fetched += len(records or [])
            if records:
                db = SessionLocal()
                try:
                    n = upsert_news(db, records)
                    total += n
                finally:
                    db.close()
        except CircuitOpenError as exc:
            # 熔断 = **数据源级**故障（连续传输层失败），不是单只股票的问题：
            #   ① 本批**提前中止**，不再对其余几百只逐只刷「跳过」日志
            #      （原行为：熔断后 299 只在同毫秒刷屏 ⇒ 日志被淹没、当天 0 行且难定位）
            #   ② 单只的解析类失败**不计入熔断**（见 enhance_adapter.get_news 的 SourceFormatError 映射）
            #      ⇒ 「1 只坏 ⇒ 整批 0 行」的旧链路已断
            aborted = True
            processed = idx - 1
            logger.error(
                "新闻刷新：数据源熔断，本批提前中止（已尝试 %d/%d 只）: %s", idx - 1, len(stocks), exc
            )
            break
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("新闻失败 %s: %s", stock.symbol, exc)

    if refresh:
        removed = _cleanup_old_news()
        # 量具（派单 §三③ 硬要求）：一行可 grep 的产出量 + 零产出分级（见 _emit_yield）
        msg = "新闻时效刷新：新增 %d 行 / 处理 %d 只 / 失败 %d 只 / 采到 %d 条 / 清理过期 %d 条%s" % (
            total, processed, failed, fetched, removed, " / 熔断中止" if aborted else ""
        )
        _emit_yield(msg, total, fetched)
    else:
        remaining = len(_pending_stocks(0, StockNews))
        logger.info("新闻采集完成：%d 只，共 %d 条（剩余 %d 只未采）", len(stocks), total, remaining)
    return total


def update_financial(limit: int = 100, refresh: bool = False) -> int:
    """采集财务指标。

    refresh=False：初始全量（近3年，跳过已采股票）
    refresh=True：刷新已采股票（近1年，覆盖最新季度财报；`ts_code` 分片游标，每轮必前进）
    """
    if refresh:
        stocks = _fin_rotate_batch(limit)
        years = 1
        logger.info("财务刷新模式：轮转取 %d 只（近1年，游标 `%s`）", len(stocks), _FIN_CURSOR_FILE)
    else:
        stocks = _pending_stocks(limit, FinancialMetric)
        years = 3
        if not stocks:
            logger.info("财务：所有股票已采集（后续用 --refresh 更新季度财报）")
            return 0

    adapter = EnhanceAdapter()
    total = 0
    failed = 0
    fetched = 0
    for stock in stocks:
        try:
            records = adapter.get_financial(stock.symbol, stock.ts_code, years=years)
            fetched += len(records or [])
            if records:
                db = SessionLocal()
                try:
                    n = upsert_financial(db, records)
                    total += n
                finally:
                    db.close()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("财务失败 %s: %s", stock.symbol, exc)
    # 量具（派单 §三③ + DSH 12:13:36 补正）：与新闻步同格式，零产出分级见 _emit_yield。
    # ⚠ 财务是**季度**数据（refresh 用 years=1）：采回的 6 个报告期常已全部入库 ⇒ 「新增 0 行」多为**正常**，
    #   故 _emit_yield 对「返回了但均已入库」判 INFO 而非 ERROR（DSH 明示「不要制造假警报」）。
    msg = "财务时效刷新：新增 %d 行 / 处理 %d 只 / 失败 %d 只 / 采到 %d 条" % (total, len(stocks), failed, fetched)
    if refresh:
        _emit_yield(msg, total, fetched)
    else:
        logger.info(msg)
    return total


def _max_trade_date() -> str:
    """库内估值表最大 trade_date（无数据返回空串）。"""
    db = SessionLocal()
    try:
        return db.execute(select(func.max(ValuationDaily.trade_date))).scalar() or ""
    finally:
        db.close()


def valuation_coverage(ge: str) -> dict:
    """估值覆盖数：`trade_date >= ge` 的 distinct ts_code / 行数（回填前后各记一次用）。"""
    db = SessionLocal()
    try:
        rows, codes = db.execute(
            select(func.count(ValuationDaily.id), func.count(distinct(ValuationDaily.ts_code)))
            .where(ValuationDaily.trade_date >= ge)
        ).one()
        return {"from": ge, "rows": int(rows or 0), "stocks": int(codes or 0)}
    finally:
        db.close()


def _valuation_yield_msg(inserted: int, updated: int, fetched: int = 0) -> str:
    """估值量具行（派单 §三③ + DSH 12:13:36 补正：估值无「只」概念 ⇒ 报「新增 N 行 / 推进到的 trade_date」）。

    `fetched` = 上游**实际返回的记录条数**（非写入行数）—— 零产出分级必须靠它区分
    「上游静默返回空（真故障）」与「返回了但均已入库/无变化（正常）」，见 `_emit_yield`。
    """
    return "估值时效刷新：新增 %d 行 / 归一 %d 行 / 采到 %d 条 / 推进到的 trade_date %s" % (
        inserted, updated, fetched, _max_trade_date() or "(库内无)",
    )


def update_valuation(limit: int = 100, refresh: bool = False,
                     start: str | None = None, end: str | None = None) -> dict:
    """采集估值（**Tushare `daily_basic` 全市场，一次调用/交易日**）。

    2026-09-16 换形态（派单 20260916-1155 ①）：
      旧 = 百度逐股 `get_valuation`（5,543 只 × 2 指标/日）且 refresh 只碰 ts_code 前 100 只
           ⇒ 实测 8-15 起逐日 `COUNT(DISTINCT ts_code)` 恒 = 100，余下 5,443 只永远轮不到；
      新 = `daily_basic(trade_date)` 单次调用拿全市场（约 5,000 只 × pe_ttm/pb/ps_ttm）。

    口径断点 `2026-08-15`（②）：**本函数只写 >= 断点的日期**，更早的百度历史在库不动；
    同 key 的旧百度行会被新口径**覆盖归一**（`source` → tushare），不留「同日两口径」。

    - `refresh=True`：增量，自库内最大 `trade_date` 次日起算（自动补漏，今天已采则不重复调用）
    - `start/end`：显式区间（回填用）；`start` 会被钳到断点，不会越界写 Tushare
    - `limit`：**保留仅为兼容旧调用点**——新链路按「交易日」粒度，与股票数无关，已忽略

    返回 `{"days","inserted","updated","calls","before","after"}`；
    `before/after` = 回填前后覆盖数（派单 §二 要求两个数字都进回执）。
    """
    from app.collectors.tushare_adapter import get_adapter

    empty = {"days": 0, "inserted": 0, "updated": 0, "calls": 0,
             "before": valuation_coverage(VALUATION_CUTOVER_DATE),
             "after": valuation_coverage(VALUATION_CUTOVER_DATE)}

    adapter = get_adapter()
    if adapter is None or not adapter.available:
        # 8-15 起 Tushare 是**唯一**允许口径（L2 硬闸禁止百度写该区间）⇒ 无降级源，
        # 只能如实报空，不得回退百度（否则要么被闸拒、要么污染同日两口径）。
        logger.warning("Tushare 不可用（token 未配置）⇒ 跳过估值采集（8-15 起唯一口径，无降级源）")
        logger.info(_valuation_yield_msg(0, 0))
        return empty

    end = end or dt.date.today().isoformat()
    if start is None:
        if refresh:
            last = _max_trade_date()
            start = (dt.date.fromisoformat(last) + dt.timedelta(days=1)).isoformat() if last else VALUATION_CUTOVER_DATE
        else:
            start = VALUATION_CUTOVER_DATE
    start = max(start, VALUATION_CUTOVER_DATE)  # 同 L2 硬闸：越界钳回，绝不写断点之前

    if start > end:
        logger.info("估值采集：区间为空（%s → %s），跳过", start, end)
        logger.info(_valuation_yield_msg(0, 0))
        return empty

    try:
        # Tushare trade_cal 返回**倒序**（近 → 远）⇒ 显式升序，保证按时间推进、日志可读
        days = sorted(adapter.trade_cal(start, end))
    except Exception as exc:  # noqa: BLE001
        logger.warning("估值采集：取交易日历失败 %s → %s: %s", start, end, exc)
        return empty
    if not days:
        logger.info("估值采集：%s → %s 无交易日，跳过", start, end)
        logger.info(_valuation_yield_msg(0, 0))
        return empty

    before = valuation_coverage(VALUATION_CUTOVER_DATE)
    logger.info("估值采集（Tushare 全市场）：%s → %s 共 %d 个交易日，调用 %d 次",
                days[0], days[-1], len(days), len(days))
    inserted = updated = calls = fetched = 0
    for d in days:
        try:
            records = adapter.valuation_long(d)
        except Exception as exc:  # noqa: BLE001
            logger.warning("估值采集失败 %s: %s", d, exc)
            continue
        calls += 1
        if not records:
            logger.warning("估值采集 %s 返回空（非交易日或接口异常）", d)
            continue
        fetched += len(records)   # 上游实返条数：与「写入行数」分开计数，供零产出分级用
        db = SessionLocal()
        try:
            r = upsert_valuation(db, records, source="tushare")
            inserted += r["inserted"]
            updated += r["updated"]
        except Exception as exc:  # noqa: BLE001
            logger.warning("估值入库失败 %s: %s", d, exc)
        finally:
            db.close()

    after = valuation_coverage(VALUATION_CUTOVER_DATE)
    logger.info("估值采集完成：%d 日 / %d 次调用，新增 %d 行、归一 %d 行；覆盖 %d → %d 只",
                len(days), calls, inserted, updated, before["stocks"], after["stocks"])
    # 量具（派单 §三③ + DSH 12:13:36 补正）：**有交易日要采却 0 行 ⇒ ERROR**（真异常）；非交易日 ⇒ INFO 属预期。
    # 第三参必须传 `fetched`（上游实返条数）而非写入行数：重复采同日 ⇒ 全被 upsert 去重（inserted=updated=0）
    # 但上游**明明返回了** ⇒ 传写入数会把「正常无变化」误报成「上游未返回任何记录」（不实表述）。
    _emit_yield(_valuation_yield_msg(inserted, updated, fetched), inserted + updated, fetched)
    return {"days": len(days), "inserted": inserted, "updated": updated,
            "calls": calls, "before": before, "after": after}
