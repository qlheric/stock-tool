"""定时任务定义（被 scheduler.py 注册执行）。

所有任务都是无参函数，独立开启自己的数据库会话，可单独测试。
任务内所有异常必须捕获，避免影响调度器其它任务。
"""
import datetime as dt
import re
from pathlib import Path

from app.core.logging import get_logger, new_task_id, task_logged, task_scope
from app.services.fetch_service import (
    fix_kline_gaps,
)
from app.utils.trade_calendar import is_trade_day

logger = get_logger("jobs", "data")

# 当日 K 线「源开始返回当日数据」的实测发布刻（交易日）。
# 判据 = logs/data-YYYYMMDD.log 里首个含 `~<当日>）` 结果行的时刻，四日实测（2026-09-18 单 `20260918-1726`）：
#   09-15 16:43:59 / 09-16 16:47:07 / 09-17 16:47:28 / 09-18 16:47:00（最晚 16:47:28）
# 取 16:50，留约 2.5 分钟余量。用途：把「当日硬要求」推迟到源真有可能给出当日数据之后 ——
# 发布刻之前任何 require_today=True 的全量拉取都注定拿不到当日，只会白跑一趟并长期占锁。
DAILY_KLINE_PUBLISH_TIME = dt.time(16, 50)


def _today_iso() -> str:
    """今天的 ISO 日期（**仅限"当日必是交易日"的任务内部使用**，调用方已过 `is_trade_day` 闸）。

    来历（2026-09-22 DSH 亲验）：涨停四池原来调 `update_zt_pools()` 用缺省日期，
    而缺省取自 **K 线最新日**，当日 K 线要 20:00 才落库
    ⇒ 16:35 取到的永远是**前一交易日**，当日池永远缺（日志实锤三条：
    09-17 写 89=09-16 家数 / 09-18 写 47=09-17 / 09-21 写 78=09-18）
    ⇒ 盘中所见官方池永远是 T-2。**改用交易日历口径（显式传当日）**。
    """
    return dt.date.today().isoformat()


# `_safe` 异常告警去重（同日同任务一条）。口径沿 `scheduler._job_error_alerted`：
# 目的只是"当天让人知道某任务挂了"，进程内变量即可（重启后重推一次无害且更简单）。
# why：若不去重，一个每 3 分钟跑的任务持续失败 ⇒ 每分钟一条 ERROR + 一条 evidence（刷屏）。
_safe_error_alerted: dict[str, str] = {}  # 任务名 -> 已告警日期（isoformat）


def _safe(name: str, fn) -> None:
    """执行任务并捕获所有异常（调度器不应因单个任务崩溃）。

    任务起止行与其内部**跨服务**日志（如 emotion_service 落 calc 文件）共用同一 `task_id`
    ⇒ 可按该字段跨分类文件 join（DSH 2026-09-18 09:18:19 §B-1 裁甲 / v1.8.17⑤）。

    🔴 2026-10-02 派单 §A1（DSH 裁甲）：原实现**吞掉异常**（不 re-raise）⇒ APScheduler 的
    `EVENT_JOB_ERROR` 永不触发 ⇒ 调度器那条告警链路对 **45 个活动任务点全部失效**（探针实测：
    裸抛任务告警 1 次 / `_safe` 包裹 0 次，异常只写日志、无人知晓）。修法 = 在原
    `logger.exception(...)` 之后**补发 `_notify_agent`**（不采用 re-raise：保持"调度器不因
    单任务崩溃"的既有契约，爆炸半径最小）。
    """
    with task_scope(new_task_id(name)):
        try:
            logger.info("========== 任务开始: %s ==========", name)
            fn()
            logger.info("========== 任务结束: %s ==========", name)
        except Exception as exc:  # noqa: BLE001
            logger.exception("任务 %s 异常: %s", name, exc)
            today = dt.date.today().isoformat()
            if _safe_error_alerted.get(name) != today:
                _safe_error_alerted[name] = today
                _notify_agent(
                    "⚠ 定时任务异常",
                    f"今天({today}) 定时任务「{name}」执行异常：{type(exc).__name__}: {exc}。"
                    "详情见日志（含 traceback），请排查。",
                    dedup_suffix=name, kind="alert",
                )


def job_pretrade() -> None:
    """盘前 08:30：拉取隔夜数据增量（日K近5日，供盘前浏览）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘前任务")
        return
    from app.services.fetch_service import fetch_daily_kline_safe

    _safe("盘前增量日K", lambda: fetch_daily_kline_safe(incremental_days=5))


@task_logged("盘中任务")
def job_intraday() -> None:
    """盘中 09:30-15:00 每 3 分钟：分钟线 + 大单刷新 + 预警扫描。

    大单成交是盘中实时数据，过期即失效，随盘中任务持续刷新。

    ⚠️ 这是一个「**盘中桶**」，不是单一职责任务。本函数里挂着 6 件事，
    停用时**必须逐条摘**，绝不能删 `scheduler.py` 里整个 `add_job(id="intraday")` ——
    否则会连带停掉 ③预警扫描 ④日内熔断 ⑤模拟盘止损 ⑥**持仓信号推送**（后者可能正在保护持仓）。
    2026-09-14 DSH 亲历：差点按"停分钟线任务"删掉整块。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘中任务")
        return
    now = dt.datetime.now().time()
    if not (dt.time(9, 30) <= now <= dt.time(15, 0)):
        logger.debug("非交易时段，跳过盘中任务")
        return
    # 🔴 2026-09-14 老大拍板「停」：本句已停用。
    #   理由（三条实测）：①`kline_minute` 表在实际全仓**只有写入/删过期、没有任何读取方**
    #   ⇒ 只写不读，零业务价值；②它每天对源高频发请求，**是本机 IP 进新浪反爬名单的元凶**
    #   （新浪分钟线端点稳定 HTTP 456；09-11 我还把它误判成"返回体变更"）；
    #   ③`knowledge/troubleshooting/2026-09-04-*.md` 记着它曾因每股 3 次重试**堵死调度线程池**。
    #   若将来要做分钟级策略，**换源方案已实测留档**（见 skill `stock-tool` §18.9）：
    #   新浪老端点 `money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData`
    #   3/3 可用、列名与 akshare 一致、替换成本极低；但**必须同时做多源回退 + 降频**。
    # _safe("盘中分钟线", lambda: update_minute_kline(freq="5", limit=100))
    _safe("盘中大单刷新", _run_big_deals_refresh)
    _safe("预警扫描", _run_alert_scan)
    _safe("日内熔断检查", _run_intraday_freeze)
    _safe("模拟盘止损检查", _run_sim_stop_check)
    _safe("持仓信号推送", _run_position_signal_push)


@task_logged("实时预警")
def job_realtime_alert() -> None:
    """盘中每 2 分钟：秒级实时预警（白名单实时价判止损）。

    与 job_intraday 的「预警扫描」（日K口径）并列——本 job 用**实时价**（腾讯 qt 秒级源，
    2s 滚动）判止损，解决「盘中空扫读上一交易日收盘价」的滞后问题。白名单收敛到
    「持仓 + 今日候选」5~10 只（老大 2026-09-22「人力可操作」约束）。
    """
    if not is_trade_day():
        return
    now = dt.datetime.now().time()
    if not (dt.time(9, 30) <= now <= dt.time(11, 30) or dt.time(13, 0) <= now <= dt.time(15, 0)):
        return
    from app.services.realtime_alert_service import check_realtime_alerts

    _safe("秒级实时预警", lambda: check_realtime_alerts(push=True))


def _run_position_signal_push() -> None:
    """盘中持仓卖出信号：danger 级（跌破止损/趋势破坏/移动止损）写站内 + 多渠道推送。

    当日去重：同一持仓同一信号类型当日只推一次；有 open 持仓（模拟盘或真实）才执行。
    """
    from app.core.database import SessionLocal
    from app.models.sim import SimPosition
    from app.services.position_signal_service import push_position_signals

    db = SessionLocal()
    try:
        sim_n = db.query(SimPosition).filter(SimPosition.status == "open").count()
        real_n = 0
        try:
            from app.models.real_position import RealPosition

            real_n = db.query(RealPosition).filter(RealPosition.status == "open").count()
        except Exception:  # noqa: BLE001
            pass
    finally:
        db.close()
    if sim_n == 0 and real_n == 0:
        logger.debug("无持仓，跳过持仓信号检查")
        return
    try:
        result = push_position_signals()
        if result.get("pushed", 0) > 0:
            logger.info("持仓卖出信号已推送 %d 条", result["pushed"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("持仓信号推送失败: %s", exc)


def _run_sim_stop_check() -> None:
    """模拟盘止损检查：触发止损平仓时推送。"""
    from app.services.sim_service import check_stop_loss

    result = check_stop_loss()
    closed = result.get("closed", 0)
    if closed:
        _wecom_push("🛑 模拟盘止损", f"本次检查触发 {closed} 笔止损平仓，已按纪律离场。\n少亏优先：止损是保护本金的第一道防线。")


def _run_intraday_freeze() -> None:
    """日内亏损熔断：仅当有 open 持仓时用实时价检查（当日 -2% 停止开新仓）。"""
    from app.core.database import SessionLocal
    from app.models.sim import SimPosition
    from app.services.risk_service import snapshot_equity

    db = SessionLocal()
    try:
        n = db.query(SimPosition).filter(SimPosition.status == "open").count()
    finally:
        db.close()
    if n == 0:
        logger.debug("无持仓，跳过日内熔断检查")
        return
    try:
        result = snapshot_equity(intraday=True)
        if result.get("warnings"):
            logger.info("日内熔断触发: %s", result)
            _wecom_push(
                "⛔ 日内亏损熔断",
                f"当日权益 {result['daily_pnl_pct']:+.2f}%，触发熔断：今日停止开新仓！\n"
                f"控制情绪，禁止加仓摊平，等明日重新评估。",
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("日内熔断检查失败: %s", exc)


def _run_big_deals_refresh() -> None:
    """刷新当日大单成交（东财滚动快照，先清当日再插入）。"""
    from app.services.fetch_ext_service import update_big_deals

    update_big_deals()


def job_big_deal_close() -> None:
    """交易日 15:01 / 15:05：收盘（集合竞价）大单补采。

    为什么必须单独补一轮（2026-10-03 立）：唯一刷新大单的路径是「盘中桶」`job_intraday`，
    它的 cron 是 `hour="9-14"`（最后 tick **14:57**），**且**函数内还有 `<= 15:00` 的时间闸
    —— 而收盘集合竞价的成交**要 15:00:00 之后**才出现在源里
    ⇒ 收盘那一段永远抓不到：09-30 库内 `max(trade_time)=14:56:08`，
    09-14 起 14 个交易日**无一行** `>= 15:00:00`（历史上 08-14/08-25 等 9 天有，逐日 id 块
    连续 = 整批一次写，更像人工/脚本盘后补拉，非调度路径）。

    幂等：`upsert_big_deals` 是「先删当日再插」⇒ 当日快照被替换为含集合竞价的收盘快照。
    两次 tick 互为重试（100 页顺序抓取约 1-2 分钟，源延迟/网络抖动时第二次兜住）。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过收盘大单补采")
        return
    _safe("收盘大单补采", _run_big_deals_refresh)


def _run_alert_scan() -> None:
    from app.services.alert_service import check_alerts

    check_alerts()


def job_posttrade() -> None:
    """盘后 15:35：日K增量 + 行业资金流 + 融资融券 + 股指期货 + 国际市场。

    日度数据在收盘后集中更新（T+1 数据自动回退到最新可用交易日）。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘后任务")
        return
    from app.services.fetch_service import fetch_daily_kline_safe, kline_completeness

    # require_today=False（2026-09-18 单 `20260918-1726`）：本任务是「盘后**尝试**把当日 K 线落库」，
    # 不是「当日就绪的守门人」。15:35 时源还没发布当日数据（见 DAILY_KLINE_PUBLISH_TIME 注释）
    # ⇒ 传 True 只会把整趟拉成空跑、外加一轮注定失败的有界重试。
    _safe("盘后增量日K", lambda: fetch_daily_kline_safe(incremental_days=5, require_today=False))
    # 结束断言（P0 要求③ · 双段化）：**独立查库**复核当日 K 线是否真的落库。
    # 不读任务返回值 —— `_safe` 吞异常且返回 None，被锁跳过时任务照样"成功"（09-17 假象根因）。
    # ①（不判负）记录当日条数与最近已发布交易日条数（基准），供事后回溯；
    # ②（判负）只有**本刻已过发布刻**而当日仍 0 条才 ERROR —— 否则 15:35 每个交易日都必然
    #   ERROR，真故障会被日噪声淹掉（2026-09-18 15:35 那两条不是故障，是时序设计问题）。
    try:
        _c = kline_completeness(dt.date.today().strftime("%Y-%m-%d"))
        logger.info(
            "盘后增量日K 结束断言①（不判负）：当日(%s) %d 条 / 最近已发布交易日 %d 条（基准）",
            _c["today"], _c["count"], _c["base"],
        )
        if _c["count"] == 0 and dt.datetime.now().time() >= DAILY_KLINE_PUBLISH_TIME:
            logger.error(
                "盘后增量日K 结束断言②**未通过**：本刻已过发布刻(%s)而当日(%s) 0 条（基准 %d）"
                "⇒ 今日 K 线仍缺，需人工/下一轮补拉",
                DAILY_KLINE_PUBLISH_TIME.strftime("%H:%M"), _c["today"], _c["base"],
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘后当日K线结束断言自身执行失败（不阻断后续任务）：%s", exc)
    _safe("盘后行业资金流", _run_industry_flows)
    _safe("盘后融资融券", _run_margin)
    _safe("盘后期货", _run_futures)
    _safe("盘后国际市场", _run_market)
    # 🔴 P1（2026-09-16 DSH 裁定① · 单 `20260916-1755`）：指标计算改「**数据依赖驱动**」——
    # 放在**写库末尾同批**触发（kline 落库成功 → 立即算指标），不猜钟表时刻。
    # 20:30 `indicator_refresh` **保留为纯兜底**（幂等先清后插），本步未达/失败时它仍兜住。
    # 耗时实测 12m35s~30m17s（全市场 5,397 只）⇒ 本任务尾巴会明显变长，属预期。
    _safe("盘后指标联动", _run_indicator_after_kline)


def _run_industry_flows() -> None:
    """行业资金流（当日板块级）。"""
    from app.services.fetch_ext_service import update_industry_flows

    update_industry_flows()


def _run_margin() -> None:
    """融资融券（T+1 发布，自动回退到最新有数据的交易日）。"""
    from app.services.fetch_ext_service import update_margin

    update_margin()


def _run_futures() -> None:
    """股指期货基差（近 30 天，upsert 增量）。"""
    from app.services.fetch_ext_service import update_futures

    update_futures(days=30)


def job_futures_catchup() -> None:
    """交易日 18:45：股指期货基差兜底重采。

    2026-12-22 立：15:35 盘后那次源常未更新（12-21 15:35 日志「股指期货入库完成：共 0 条」，
    当日 futures_daily 缺 12-21；次日 08:39 才补到 4 条）→ 18:45 复采一次（upsert 幂等）。
    """
    if not is_trade_day():
        return
    _safe("盘后期货兜底", _run_futures)


def _run_market() -> None:
    """国际市场（美股/港股/外汇，近 30 天，upsert 增量）。"""
    from app.services.fetch_ext_service import update_market

    update_market(days=30)


def job_daily_check() -> None:
    """每日 21:00：数据自检与补缺（近6个月缺失交易日）+ 胜率回填兜底。

    进化兜底：20:05 进化若因服务未运行/失败而错过，21:00 补记录当日选股 +
    中枢提炼下发（幂等，保证进化链不断）。

    执行顺序（2026-08-28 调整）：轻步骤（概念板块刷新/胜率回填）前置，
    重步骤（补缺/进化兜底）后置——8-27 曾因"进化记录兜底"长时间未完成，
    导致排在后面的"概念板块刷新"未执行，concept_board 行情停在 8-26。
    """
    _safe("概念板块刷新", _run_concept_refresh)
    _safe("胜率回填兜底", _run_winrate_backfill)
    _safe("数据自检补缺", lambda: fix_kline_gaps())
    _safe("进化记录兜底", _run_evolution_fallback)
    _safe("消息有效性闭环", _run_news_effect_cycle)
    _safe("股票列表刷新", _run_stock_list_refresh)
    _safe("数据合格证书", _run_dq_certificate)


def _run_dq_certificate() -> None:
    """每日 21:00：数据合格证书（A8 · P0-DQ；调既有数据健康尺 → 落 JSON+DB）。"""
    from app.services.dq_certificate_service import run_dq_certificate

    cert = run_dq_certificate()
    logger.info("数据合格证书: passed=%s defects=%s", cert.get("passed"),
                (cert.get("summary") or {}).get("defects"))


def job_stock_list_refresh() -> None:
    """每日 21:05：股票列表刷新（增量拉取上市新股）+ Tushare 每日交叉校验（D9-P1）。"""
    _safe("股票列表刷新", _run_stock_list_refresh)
    _safe("Tushare 交叉校验", _run_tushare_check)


def _run_stock_list_refresh() -> None:
    """每日刷新股票列表：增量拉取上市新股（stock_basic 不自动更新会导致新股如宇树 688836 查不到）。"""
    import akshare as ak

    from app.core.database import SessionLocal
    from app.services.ingest import upsert_stock_basic

    try:
        df = ak.stock_info_a_code_name()
        records = [{"symbol": str(r["code"]).zfill(6), "name": str(r["name"]).strip()} for _, r in df.iterrows()]
        db = SessionLocal()
        try:
            created, updated = upsert_stock_basic(db, records)
            logger.info("股票列表刷新: 新增 %d, 更新 %d（共 %d 只）", created, updated, len(df))
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("股票列表刷新失败: %s", exc)


def _run_tushare_check() -> None:
    """D9-P1：Tushare 每日交叉校验（新股捕捉 + 估值对账），股票列表刷新后执行。

    免费档限频：stock_basic / daily_basic 各 1 次/小时 → 每天各调一次；
    仅异常时推微信（避免每日刷屏），正常只写日志。
    """
    from app.services.push_service import push_message
    from app.services.tushare_check_service import check_new_stocks, check_valuation

    today = dt.date.today().isoformat()
    lines = []

    # ① 新股交叉校验（stock_basic，不依赖交易日）
    try:
        new_result = check_new_stocks()
        missing = new_result.get("missing") or []
        if missing:
            lines.append(f"🆕 本地缺失新股 {len(missing)} 只：")
            for r in missing[:10]:
                lines.append(
                    f"  {r.get('ts_code')} {r.get('name')}（上市 {r.get('list_date', '')}）"
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tushare 新股校验异常: %s", exc)

    # ② 估值对账（daily_basic，仅交易日）
    if is_trade_day():
        try:
            val_result = check_valuation(today)
            alerts = val_result.get("alerts") or []
            if alerts:
                lines.append(f"⚠ 估值对账 {len(alerts)} 条差异>20%：")
                for a in alerts[:10]:
                    lines.append(
                        f"  {a['ts_code']} {a['indicator']} 本地{a['local']:.2f} "
                        f"vs Tushare{a['tushare']:.2f}（{a['dev']:.0%}）"
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Tushare 估值对账异常: %s", exc)

    if lines:
        try:
            push_message(f"Tushare 交叉校验 {today}", "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Tushare 校验推送失败: %s", exc)


def _run_news_effect_cycle() -> None:
    """消息有效性闭环：采集事件 → 回填板块表现 → 进化发酵率（消息→市场把握）。"""
    try:
        from app.services.news_effect_service import run_news_effect_cycle

        result = run_news_effect_cycle()
        logger.info("消息有效性闭环: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("消息有效性闭环失败: %s", exc)


def _screener_record_count(db, today: str) -> int:
    """当日「选股侧」记录数（`screener_*` ∪ `industry`），供 21:00 兜底防重跑判据用。

    口径（🔴 2026-09-16 DSH 裁定③ · 单 `20260916-1755`）：表 `strategy_evolution`；
    `strategy_type LIKE 'screener_%' OR = 'industry'`；`trade_date == today`。
    **不纳入** morning / tail / microdragon / watch_* / build_candidate —— 它们**不依赖指标**，
    窗口张开时照样有记录，用它们计数等于「0 样本也算已记录」，判据失效。
    """
    from sqlalchemy import func, or_

    from app.models.evolution import StrategyEvolution

    return int(
        db.query(func.count(StrategyEvolution.id))
        .filter(
            StrategyEvolution.trade_date == today,
            or_(
                StrategyEvolution.strategy_type.like("screener_%"),
                StrategyEvolution.strategy_type == "industry",
            ),
        )
        .scalar()
        or 0
    )


def _run_evolution_fallback() -> None:
    """进化兜底：记录当日选股 → 回填 → 提炼 → 中枢进化下发权重（幂等）。

    数据完整性保护（宁缺毋滥）：当日 evo_pause 标志或 K线不完整时，仅回填历史
    （不记录/不提炼/不中枢决策），避免断网/数据不全污染进化。
    """
    if not is_trade_day():
        logger.info("非交易日（周末/节假日），跳过进化兜底（无当日选股数据）")
        return
    if _evolution_paused():
        logger.info("进化兜底暂停：今日数据不完整（evo_pause 标志），仅回填历史")
        try:
            from app.services.evolution_service import backfill_evolution

            backfill_evolution()
        except Exception as exc:  # noqa: BLE001
            logger.warning("暂停期回填失败: %s", exc)
        return

    # 自动校验今日 K 线完整度（断网/补拉失败时暂停进化兜底决策）
    try:
        from app.services.fetch_service import kline_completeness

        today = dt.date.today().isoformat()
        comp = kline_completeness(today)
        if comp.get("need"):
            logger.warning("进化兜底暂停：今日 K 线不完整（%s，基准 %s），仅回填历史",
                           comp.get("count", 0), comp.get("base", 0))
            try:
                from app.services.evolution_service import backfill_evolution

                backfill_evolution()
            except Exception as exc:  # noqa: BLE001
                logger.warning("暂停期回填失败: %s", exc)
            return
    except Exception as exc:  # noqa: BLE001
        logger.warning("进化兜底 K线完整度校验失败(跳过, 继续): %s", exc)

    # 兜底防重跑（2026-08-28 修复）：今日 20:05 主进化已完成（evolution_round 已有今日轮次）时，
    # 跳过 record/提炼/中枢重跑——record 会重扫全市场选股（5508 只 × 5 策略 ≈ 15min+），
    # 8-27 曾因此拖垮 daily_check 后续步骤（"概念板块刷新"未执行，concept_board 停在 8-26）。
    # 仅做轻量回填（幂等），保证兜底只在主进化失败/未运行时真正兜底。
    try:
        from app.core.database import SessionLocal
        from app.models.master_strategy import EvolutionRound

        db = SessionLocal()
        try:
            today = dt.date.today().isoformat()
            round_exists = (
                db.query(EvolutionRound).filter(EvolutionRound.trade_date == today).first()
                is not None
            )
            # 🔴 P1（2026-09-16 DSH 裁定③ · 单 `20260916-1755`）：判据加「**当日选股侧记录数 > 0**」。
            # 病灶：20:05 主进化在「指标未就绪」窗内跑，也会建出当日 evolution_round ⇒
            # 旧判据（只看轮次）下 21:00 兜底**跳过 record** ⇒ 那份 0 样本被永久锁死
            # （库内实测：09-15 / 09-16 选股侧各 **0 条**，09-14 走兜底才有 95 条）。
            # 「没记到东西」不算「已完成」；轮次在但选股侧 0 条 ⇒ 仍执行 record（幂等 upsert）。
            rec_n = _screener_record_count(db, today)
        finally:
            db.close()
        if round_exists and rec_n > 0:
            logger.info(
                "进化兜底跳过：今日进化已完成（evolution_round 已有 %s 记录，选股侧 %d 条），仅回填历史",
                today, rec_n,
            )
            try:
                from app.services.evolution_service import backfill_evolution

                backfill_evolution()
            except Exception as exc:  # noqa: BLE001
                logger.warning("兜底回填失败: %s", exc)
            return
        # 可 grep 的理由行（验收判据①）：轮次在但选股侧 0 条 ⇒ 「没记到东西」不算已完成
        logger.info(
            "进化兜底不跳过（轮次存在=%s，当日选股侧 %d 条）-> 执行 record_daily_strategies",
            round_exists, rec_n,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("进化兜底防重跑检查失败(继续执行兜底): %s", exc)

    try:
        from app.services.evolution_service import record_daily_strategies

        record_daily_strategies()
        logger.info("自检-进化记录兜底完成")
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-进化记录兜底失败: %s", exc)
    try:
        from app.services.evolution_service import backfill_evolution, refine_skills

        backfill_evolution()
        refine_skills()
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-进化回填兜底失败: %s", exc)
    try:
        from app.services.master_strategy_service import run_evolution_round

        round_result = run_evolution_round()
        logger.info("自检-中枢进化兜底: %s", round_result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-中枢进化兜底失败: %s", exc)


def _write_alive_marker() -> None:
    """写调度器活性标记（D7 方案B，2026-08-29）。

    心跳作业一开始就写标记（在跑任何长任务之前），watchdog 据此判断调度器
    是否静默停摆（8-28 排障：进程活着+端口正常但调度器死了，watchdog 只查端口
    无法自愈）。标记文件 = logs/scheduler_alive.txt，内容含服务 PID 供排查。

    心跳每 5 分钟一次；补拉等长任务在后台守护线程（见 job_heartbeat），
    不阻塞心跳 → 长任务期间标记持续新鲜，不会误判。
    """
    try:
        import os
        from pathlib import Path

        from app.core.config import LOG_DIR

        marker = Path(LOG_DIR) / "scheduler_alive.txt"
        marker.write_text(
            f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()}\n",
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("活性标记写入失败: %s", exc)


@task_logged("心跳自检")
def job_heartbeat() -> None:
    """每 5 分钟：心跳自检。

    - 记录服务存活（排查"打不开页面"时看日志最后心跳时间）
    - 轻量检查 8765 端口监听是否正常（服务进程活着但端口丢失 = 异常）
    - 检查当天数据完整性：交易日收盘后若 K 线严重缺失，补拉（断网续联兜底）
    - 写调度器活性标记（D7：watchdog 活性检查的数据源）
    """
    import socket

    _write_alive_marker()  # 先写活性标记，再执行自检/补拉

    # 1. 端口健康
    port_ok = False
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(("127.0.0.1", 8765))
        s.close()
        port_ok = True
    except Exception:  # noqa: BLE001
        port_ok = False
    # 2. 当天数据检查（交易日收盘后）
    data_ok = True
    try:
        today = dt.date.today().isoformat()
        now = dt.datetime.now()
        if is_trade_day(today) and now.time() >= dt.time(15, 30):
            from app.services.fetch_service import fetch_daily_kline_safe, kline_completeness

            st = kline_completeness(today)
            if st["need"]:
                data_ok = False
                logger.info("心跳：今日 K 线仅 %s 条（基准 %s），触发补拉（断网续联）", st["count"], st["base"])

                def _heartbeat_fetch() -> None:
                    from app.services.fetch_service import fetch_daily_kline_safe

                    try:
                        # 按发布刻分档（2026-09-18 单 `20260918-1726`）：
                        # 发布刻前当日数据在源里根本不存在 ⇒ require_today=True 只会把整趟拉成
                        # 空跑（09-18 实测：15:41 起持锁 ≥100 分钟、每 5 分钟复发一次，并把 15:35
                        # 的 posttrade 挤掉）；发布刻后维持 True（原逻辑）。
                        # 两档都照做 5 日增量补缺 ⇒ 断网续联不受影响。
                        _require_today = dt.datetime.now().time() >= DAILY_KLINE_PUBLISH_TIME
                        fetch_daily_kline_safe(incremental_days=5, require_today=_require_today)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("心跳-补拉失败: %s", exc)

                # 后台线程补拉：全量遍历约 90 分钟，同步执行会占满调度 worker 导致心跳自断
                import threading

                threading.Thread(target=_heartbeat_fetch, daemon=True).start()
    except Exception as exc:  # noqa: BLE001
        logger.warning("心跳-数据检查失败: %s", exc)
    logger.info(
        "心跳：端口 %s，今日数据 %s",
        "OK" if port_ok else "异常",
        "OK" if data_ok else "已触发补拉",
    )


def job_daily_data_ready() -> None:
    """每日 20:00：保障今日数据就绪（全市场日K若未更新则补跑，完成后回填刷新页面数据）。

    背景：全市场日 K 增量更新较慢（15:35 盘后开跑可能未完成/错过），
    20:00 兜底确保"今日数据"在晚间就绪：K 线未到今日 → 补跑；
    已就绪 → 直接胜率/进化回填 + 预热页面缓存。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过数据就绪检查")
        return
    _safe("今日数据就绪", _run_daily_data_ready)


def _run_daily_data_ready() -> None:
    """执行今日数据就绪流程。"""
    from app.services.fetch_service import fetch_daily_kline_safe, kline_completeness

    today = dt.date.today().isoformat()
    st = kline_completeness(today)

    if not st["need"]:
        logger.info("今日 K 线已就绪（%s 条，基准 %s），执行回填刷新", st["count"], st["base"])
    else:
        logger.info("今日 K 线未就绪（%s/%s），补跑全市场日K更新（约 10-30 分钟）…", st["count"], st["base"])
        # require_today=True：兜底任务，走到这里就是「今日未就绪」；若仍拿不到当日 ⇒ 首轮后自动重试 1 轮
        res = fetch_daily_kline_safe(incremental_days=5, require_today=True)
        st2 = kline_completeness(today)  # 补拉后复核，别用补拉前的陈旧 st["need"] 判失败
        if st2["need"] and not (res or {}).get("today_cnt"):
            logger.error(
                "今日数据就绪兜底**失败**：补拉后仍无当日数据（返回 %s，基准 %s）⇒ 夜间数据链需人工介入",
                res, st2["base"],
            )

    # 回填刷新：早盘/尾盘/进化胜率
    _run_winrate_backfill()

    # 预热页面数据（大盘概览缓存过期重建，让页面直接显示今日数据）
    try:
        from app.services.market_service import get_overview

        get_overview(use_cache=False)
        logger.info("今日数据就绪流程完成（页面可显示今日数据）")
    except Exception as exc:  # noqa: BLE001
        logger.warning("今日数据预热失败: %s", exc)

    # 刷新今日复盘缓存：盘中可能已生成不完整缓存（is_ready 判定只挡盘中请求，
    # 不挡 15:00 后读旧缓存），数据就绪后强制删除，让 /reports/daily 用收盘数据重建
    try:
        from pathlib import Path

        from app.core.config import DATA_DIR

        report_file = Path(DATA_DIR) / "reports" / f"daily_{today}.json"
        if report_file.exists():
            report_file.unlink()
            logger.info("今日复盘缓存已清除（收盘数据就绪后重建）")
    except Exception as exc:  # noqa: BLE001
        logger.warning("今日复盘缓存清除失败: %s", exc)


def _run_winrate_backfill() -> None:
    """胜率回填兜底：确保早盘宝/尾盘宝/策略进化的历史表现每天至少回填一次。

    主回填时机（早盘 9:26 / 尾盘 14:30 / 进化 16:00）若因服务未运行而错过，
    21:00 自检兜底补回填（幂等：只处理 pct_1d 为空的记录）。
    """
    try:
        from app.services.morning_service import _backfill_morning

        _backfill_morning()
        logger.info("自检-早盘宝胜率回填完成")
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-早盘宝回填失败: %s", exc)
    try:
        from app.services.tail_service import _backfill_results

        _backfill_results()
        logger.info("自检-尾盘宝胜率回填完成")
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-尾盘宝回填失败: %s", exc)
    try:
        from app.services.evolution_service import backfill_evolution, refine_skills

        backfill_evolution()
        refine_skills()
        logger.info("自检-策略进化回填与提炼完成")
    except Exception as exc:  # noqa: BLE001
        logger.warning("自检-策略进化回填失败: %s", exc)


def job_enhance_refresh() -> None:
    """每日 19:30：增强数据时效维护（新闻/财务/估值）。

    轮转策略：每天刷新前 N 只已采集股票的新闻+财务+估值，
    分多天完成全市场，保证季度财报/日度估值持续更新。
    """
    from app.services.fetch_enhance_service import (
        update_financial,
        update_news,
        update_valuation,
    )

    # 新闻每天刷新 300 只（**轮转游标**：最久未更新优先）+ 清理 30 天前过期
    _safe("新闻时效刷新", lambda: update_news(limit=300, refresh=True))
    # 财务每天刷新 100 只（同上轮转，~56 天轮完全市场，新财报自动追加）
    _safe("财务时效刷新", lambda: update_financial(limit=100, refresh=True))
    # 估值（2026-09-16 换形态）：Tushare `daily_basic` 单次调用拿全市场，按交易日推进；
    # 自库内最大 trade_date 次日算起 ⇒ 约 1 次调用/日，不再受「前 100 只」限制。
    _safe("估值时效刷新", lambda: update_valuation(refresh=True))


def job_screener_precompute() -> None:
    """交易日 15:45：预计算 8 个内置策略的选股结果并落当日缓存。

    选中 15:45（15:40 分钟线归档之后）是因为缓存键含「数据版本 = 各表最新日期」，
    必须在当日 K 线/指标写完之后跑才有意义；跑早了键会指向旧版本、次日点击仍要实算。
    非交易日跳过（K 线未更新，预计算只会产出与上一交易日同键的冗余文件）。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过选股缓存预计算")
        return
    from app.services.screener_service import precompute_screener_cache

    _safe("选股缓存预计算", precompute_screener_cache)


def job_indicator_refresh() -> None:
    """每日 20:30：全市场技术指标预计算（indicator_daily）。

    指标是选股器技术因子（MA/MACD/RSI/KDJ/量比）的数据源；若不定时刷新，
    指标会停在最后一次手动计算日，选股将用过期的 MA/RSI 判断（曾停更数日）。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过指标预计算")
        return
    _safe("指标预计算", _run_indicator_refresh)


def _run_indicator_refresh() -> None:
    """全市场指标重算（先清后插，幂等）。"""
    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily
    from app.models.stock import StockBasic
    from app.services.indicator_service import compute_and_store

    db = SessionLocal()
    try:
        codes = db.query(KlineDaily.ts_code).distinct().subquery()
        stocks = (
            db.query(StockBasic)
            .join(codes, StockBasic.ts_code == codes.c.ts_code)
            .filter(StockBasic.is_active == 1)
            .all()
        )
    finally:
        db.close()
    ok = fail = skip = 0
    for s in stocks:
        try:
            n = compute_and_store(s.ts_code)
            if n:
                ok += 1
        except (TypeError, ValueError) as exc:
            # 2026-09-29 DSH：**「数据不足」不等于「计算失败」**。
            #   实测（09-28 20:17）：当日 K 线拉不到的票（见 kline_backfill_state.pending）
            #   让指标输入成 None ⇒ `unsupported operand type(s) for -: 'float' and 'NoneType'`
            #   ⇒ 旧口径一律计入 fail ⇒ **虚高失败数、掩盖真因**（当晚 21 只全属此类）。
            #   ⇒ 归"跳过（数据不足）"，留可 grep 的理由行；其余 TypeError/ValueError 仍算失败。
            if "unsupported operand type" in str(exc) or "NoneType" in str(exc):
                skip += 1
                logger.info("指标计算跳过 %s：当日行情缺失（数据不足，非失败）", s.symbol)
            else:
                fail += 1
                logger.warning("指标计算失败 %s: %s", s.symbol, exc)
        except Exception as exc:  # noqa: BLE001
            fail += 1
            logger.warning("指标计算失败 %s: %s", s.symbol, exc)
    logger.info(
        "指标预计算完成：成功 %d，跳过(数据不足) %d，失败 %d（全市场 %d 只）",
        ok, skip, fail, len(stocks),
    )


# 可 grep 的理由行前缀（验收判据②：触发失败/未达 ⇒ 必须留下可 grep 的理由行）
_INDICATOR_LINK_MARK = "盘后指标联动"


def _run_indicator_after_kline() -> None:
    """🔴 P1（2026-09-16 DSH 裁定① · 单 `20260916-1755`）：K 线落库后同批算指标。

    **判据与 P0-a 同源、不新造口径** —— `assert_indicator_ready` 的反向条件：
    `kline_daily MAX == today` 才算「当日 bar 已落库」，才入场；未达则**不入场**
    （不猜时刻、不用旧 kline 白算），留理由行后交 20:30 `indicator_refresh` 兜底。

    为什么必须判「== today」而不是「直接算」：`kline` 到达时刻不由本系统决定
    （09-16 实测当日 bar **15:46** 才落），拿旧 kline 算指标会**反向张开**一个
    「指标比 kline 旧」的更长的窗（直到 20:30 才修正）——那正是本单要治的病。
    """
    from sqlalchemy import func

    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily

    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        k_max = db.query(func.max(KlineDaily.trade_date)).scalar()
    finally:
        db.close()

    if k_max != today:
        # 未达：当日 bar 还没落库 ⇒ 留可 grep 的理由行，交 20:30 原任务兜底
        logger.info(
            "%s: 未入场 —— kline_daily MAX=%s != today=%s（当日 bar 未落库），交 20:30 indicator_refresh 兜底",
            _INDICATOR_LINK_MARK, k_max or "(空)", today,
        )
        return

    _run_indicator_refresh()  # 幂等（先清后插），与 20:30 原任务同一实现、同一口径
    logger.info("%s: 已触发并完成（kline_daily MAX=%s）", _INDICATOR_LINK_MARK, k_max)


def job_news_flash() -> None:
    """每 30 分钟：财经快讯实时刷新（板块标注 + 无用过滤 + 超期清理）。"""
    from app.services.fetch_news_flash_service import update_news_flash

    _safe("快讯实时刷新", lambda: update_news_flash(limit=200))


def job_daily_review() -> None:
    """交易日 15:30：收盘后推送每日复盘（行情分析/预测/胜率判定点/建仓建议）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过复盘推送")
        return
    _safe("每日复盘推送", _run_daily_review)


def job_strategy_evolution() -> None:
    """交易日 16:00：策略自我进化（记录当日选股 → 回填表现 → 提炼技能）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过策略进化")
        return
    _safe("策略自我进化", _run_strategy_evolution)


def _evolution_paused() -> bool:
    """进化暂停检查：当日数据不完整（如早盘宝错过）时，通过标志文件暂停进化闭环。

    标志文件：data/evo_pause_YYYY-MM-DD（存在则当日跳过记录/中枢/参数进化）。
    明天无标志自动恢复。宁缺毋滥：不基于不完整数据做进化决策。
    """
    try:
        from app.core.config import DATA_DIR

        p = DATA_DIR / f"evo_pause_{dt.date.today().isoformat()}"
        return p.exists()
    except Exception:  # noqa: BLE001
        return False


def _run_strategy_evolution() -> None:
    """执行策略进化全流程：基础进化（记录/回填/提炼技能）→ 中枢进化（终极策略/下发权重/记录轮次）。

    数据完整性保护（宁缺毋滥，不基于不完整数据决策）：
    - 当日有 evo_pause 标志 → 暂停
    - 今日 K 线不完整（kline_completeness.need，即条数 < max(3000, 基准*95%)，
      断网/补拉失败时触发）→ 自动暂停，仅回填历史
    二者均只保留历史回填（无害有益），不记录/提炼/中枢/参数决策。
    """
    if _evolution_paused():
        logger.info("进化暂停：今日数据不完整（evo_pause 标志），跳过记录与决策，仅回填历史")
        try:
            from app.services.evolution_service import backfill_evolution

            backfill_evolution()
        except Exception as exc:  # noqa: BLE001
            logger.warning("暂停期回填失败: %s", exc)
        return

    # 自动校验今日 K 线完整度（断网/补拉失败时暂停进化，保护进化不被不完整数据污染）
    try:
        from app.services.fetch_service import kline_completeness

        today = dt.date.today().isoformat()
        comp = kline_completeness(today)
        if comp.get("need"):
            logger.warning(
                "进化暂停：今日 K 线不完整（%s/%s，基准 %s），断网或补拉失败 → 仅回填历史",
                comp.get("count", 0), "基准" if comp.get("base") else "无", comp.get("base", 0),
            )
            try:
                from app.services.evolution_service import backfill_evolution

                backfill_evolution()
            except Exception as exc:  # noqa: BLE001
                logger.warning("暂停期回填失败: %s", exc)
            # 通知用户：断网导致进化暂停，提醒保持网络（微信 Bot + PushPlus 双通道）
            try:
                from app.collectors.jobs import _notify_agent

                _notify_agent(
                    "⚠ 进化暂停（数据不完整）",
                    f"今天({today}) K 线仅 {comp.get('count', 0)} 条（基准约 {comp.get('base', 0)}），"
                    "可能因断网/数据未补全。为保证进化不被不完整数据污染，已自动跳过今日进化决策，"
                    "仅回填历史。请保持网络畅通，数据补全后明日自动恢复进化。",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("进化暂停提醒失败: %s", exc)
            return
    except Exception as exc:  # noqa: BLE001
        logger.warning("进化 K 线完整度校验失败(跳过校验, 继续): %s", exc)

    from app.services.evolution_service import run_evolution

    try:
        result = run_evolution()
        logger.info("策略进化完成: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("策略进化失败: %s", exc)

    # 中枢进化：汇总所有策略 → 终极策略 → 下发权重 → 记录轮次（循环迭代闭环）
    try:
        from app.services.master_strategy_service import run_evolution_round

        round_result = run_evolution_round()
        logger.info("策略进化中枢完成: %s", round_result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("策略进化中枢失败: %s", exc)

    # 终极进化：因子参数进化（基于已发生数据回放，网格搜索最优因子参数 → 下发选股）
    try:
        from app.services.strategy_evolve_params import evolve_parameters

        param_result = evolve_parameters()
        logger.info("因子参数进化完成: %s", param_result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("因子参数进化失败: %s", exc)


def _run_daily_review() -> None:
    """生成并推送每日复盘（多渠道：企业微信 + 个人微信）。同时生成前端复盘报告缓存。

    修复（2026-08-27）：复盘推送(review_push_service)与前端报告(/reports/daily)原为两套，
    推送不生成缓存 → "有推送但网页无数据"。现推送后同步生成 generate_report 缓存，
    保证推送与网页一致（网页直接能看当日复盘）。
    """
    from app.services.review_push_service import push_daily_review

    try:
        result = push_daily_review()
        logger.info("每日复盘推送完成: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("每日复盘推送失败: %s", exc)
    # 同步生成前端复盘报告缓存（无则生成；有则跳过）
    try:
        import json
        from pathlib import Path

        from app.core.config import DATA_DIR

        today = dt.date.today().isoformat()
        cache = DATA_DIR / "reports" / f"daily_{today}.json"
        if not cache.exists():  # 仅当缓存未生成时生成（复盘在收盘后，安全）
            from app.services.report_service import generate_report

            report = generate_report(date=today)
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
                logger.info("复盘推送后已生成前端报告缓存: %s", cache.name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("复盘报告缓存写入失败: %s", exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘报告缓存生成失败: %s", exc)


def job_morning_screen() -> None:
    """工作日 09:26：早盘宝竞价选股（9:25 开盘价确定后生成）→ 站内 + 企微推送。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过早盘宝")
        return
    _safe("早盘宝竞价选股", _run_morning)


def job_morning_stat() -> None:
    """交易日 15:00 收盘后：统计当日早盘宝选股表现（当日收盘 vs 竞价价）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过当日统计")
        return
    _safe("早盘宝当日表现统计", _run_morning_stat)


def _run_morning_stat() -> None:
    """统计当日早盘宝选股收盘表现并推送。"""
    from app.services.morning_service import update_day_performance

    summary = update_day_performance()
    picked = summary.get("picked", 0)
    closed = summary.get("closed", 0)
    if not closed:
        logger.info("早盘宝当日统计：今日无已收盘选股（picked=%d）", picked)
        return
    logger.info(
        "早盘宝当日表现：%d 只，均涨 %s%%，上涨 %d/%d（胜率 %s%%）",
        closed, summary.get("avg_pct"), summary.get("win_count"), closed, summary.get("win_rate"),
    )


def _morning_is_source_failure(result: dict) -> bool:
    """判定 `scanned == 0` 属「数据源故障」还是「正常无结果」（可机械判）。

    正常 scanned=0 的四条路径都自带标记，逐条排除：
      · 非交易日           -> `is_trade_day == False`
      · 生成中 / 竞价未开始 -> `status == generating / pending`
      · 错过竞价窗口        -> `status == missed`
      · 情绪闸门拦截        -> `status == emotion_blocked`
    余下「无 `status` 且非非交易日」却 scanned==0 = 走完了完整选股流程却一只都没扫到 = **源故障**。
    """
    if result.get("scanned"):
        return False
    if result.get("is_trade_day") is False:
        return False
    return not result.get("status")


def _run_morning() -> None:
    """运行早盘宝并推送结果。"""
    from app.services.morning_service import run_morning_screen

    result = run_morning_screen(limit=10)
    if not result.get("results"):
        scanned = result.get("scanned") or 0
        if not scanned and _morning_is_source_failure(result):
            # 一只都没扫到 = 外部源故障，**不是**「今天没选中」。
            # 2026-09-24 事故：死代理让腾讯/新浪两源全灭，此处曾输出「今日无入选股票」，
            # 把故障说成正常 ⇒ 主力产品之一全天静默消失、零告警。
            from app.collectors import _proxy_guard
            from app.services.push_service import push_message

            now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            logger.error(
                "早盘宝：scanned=0（一只都没扫到）⇒ 判为数据源故障，非「今日无入选」；"
                "date=%s 代理状态=%s 采集刻=%s",
                result.get("date"), _proxy_guard.describe(), now,
            )
            try:
                push_message(
                    f"⚠ 早盘宝源故障 {result.get('date')}",
                    f"早盘宝扫描到 0 只股票 ⇒ 外部数据源故障（**不是**「今日无入选股票」）。\n"
                    f"日期：{result.get('date')}\n"
                    f"代理状态：{_proxy_guard.describe()}\n"
                    f"采集刻：{now}\n"
                    "请查 logs/data-*.log 里「实时快照：腾讯/新浪两源全部失败」那一行的根因。",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("早盘宝源故障告警推送失败: %s", exc)
            return
        logger.info("早盘宝：今日无入选股票（scanned=%d，属正常信息态）", scanned)
        # 2026-09-29 DSH：**零入选也必须落当日锁定件**。
        #   来历：09-24 事故的验收面是 09:45 `job_morning_health`——它把「锁定件缺失」当红，
        #   用来抓"主力产品静默消失"。但零入选（情绪闸门拦截 `emotion_blocked` 等）此前**不落件**
        #   ⇒ 09-29 实测把正常信息态报成 `ERROR 早盘宝自检不通过`（正常态被计为失败，虚高计数）。
        #   补落件后：「缺件」重新只表示**任务没跑**（防线更准），零入选则留 `status`/`picks: []` 供查。
        #   只在当日尚未锁定时写 ⇒ 不会覆盖已生成的有效批次。
        try:
            from app.services.morning_service import _morning_cache_path, _save_locked_result

            _today = result.get("date") or dt.date.today().isoformat()
            if not _morning_cache_path(_today).exists():
                _save_locked_result(_today, result)
                logger.info("早盘宝：已落当日锁定件（零入选·status=%s）", result.get("status"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("早盘宝：零入选落锁定件失败（不影响主流程）: %s", exc)
        return

    # 站内推送（写入预警记录，前端可查）
    _push_morning_to_records(result)
    # 多渠道推送（企业微信 + 个人微信）
    _push_morning_notify(result)


def job_morning_health() -> None:
    """交易日 09:45：早盘宝自检 —— 当日锁定文件不存在 ⇒ 推送告警。

    来历（2026-09-24 事故）：09:26 的任务「成功」结束（源被死代理全灭 ⇒ 扫 0 只 ⇒
    日志写「今日无入选股票」），但当日 `morning_<today>.json` **根本没生成**，全天零告警
    ⇒ 主力产品之一静默消失。本任务即该场景的验收项：只要当日锁定文件缺失就必响。
    """
    if not is_trade_day():
        return
    from app.collectors import _proxy_guard
    from app.services.morning_service import _morning_cache_path
    from app.services.push_service import push_message

    today = _today_iso()
    path = _morning_cache_path(today)
    if path.exists():
        logger.info("早盘宝自检：%s 锁定文件存在（%s）", today, path.name)
        return

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    detail = (
        f"当日锁定文件不存在：{path}\n"
        f"采集刻：{now}\n"
        f"代理状态：{_proxy_guard.describe()}\n"
        "可能原因：外部源故障（如死代理）／选股流程异常／调度未触发。\n"
        "请查 logs/data-*.log 里 09:26 前后的「早盘宝」记录。"
    )
    logger.error("早盘宝自检不通过：%s｜%s", today, detail.replace("\n", " | "))
    try:
        push_message(f"⚠ 早盘宝未生成 {today}", detail)
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝自检告警推送失败: %s", exc)


def _push_morning_to_records(result: dict) -> None:
    """把早盘宝结果写入预警记录（站内可见）。"""
    import json

    from app.core.database import SessionLocal
    from app.models.alert import AlertRecord

    db = SessionLocal()
    try:
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for item in result["results"][:10]:
            reasons = "；".join((item.get("reasons") or [])[:3])
            db.add(
                AlertRecord(
                    rule_id=0,
                    ts_code=item["symbol"],
                    content=f"[早盘宝] {item['name']}({item['symbol']}) {item.get('suggestion','')} "
                            f"评分{item.get('refine_score') or item.get('score') or '--'} 竞价{item.get('pct_chg') or 0:+.1f}% | {reasons}",
                    triggered_at=now,
                    status="created",
                )
            )
        db.commit()
        logger.info("早盘宝结果已写入站内记录 %d 条", len(result["results"]))
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝站内记录写入失败: %s", exc)
    finally:
        db.close()


def _push_morning_notify(result: dict) -> None:
    """多渠道推送早盘宝摘要（企业微信 + 个人微信）。"""
    from app.services.push_service import push_message

    sugg_icon = {"重点布局": "🔥", "关注": "⭐", "观察": "👀"}
    lines = [f"☀️ 早盘宝 {result['date']}｜适合今日关注的股票："]
    for item in result["results"][:8]:
        icon = sugg_icon.get(item.get("suggestion", ""), "·")
        pct = item.get("pct_chg")
        score = item.get("refine_score") or item.get("score")
        lines.append(
            f"{icon} {item['name']}（{item['symbol']}）{item.get('suggestion','')} "
            f"竞价 {pct:+.1f}% 评分 {score}" if pct is not None
            else f"{icon} {item['name']}（{item['symbol']}）{item.get('suggestion','')} 评分 {score}"
        )
    lines.append("")
    # 2026-12-10（b25 推送分档）：标出该策略当前档位，让人一眼知道该不该跟
    try:
        from app.services.strategy_tier import push_hint

        hint = push_hint("morning")
        if hint:
            lines.append(hint)
    except Exception:  # noqa: BLE001
        pass
    lines.append("⚠ 竞价推断仅供参考，开盘后结合实时盘面决策，止损优先。")
    try:
        push_message("早盘宝 " + result["date"], "\n".join(lines))
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝推送失败: %s", exc)


@task_logged("缓存清理")
def job_cleanup_caches() -> None:
    """每日 03:00：清理使用后产生的无用缓存 + 数据保留策略。

    缓存：__pycache__ / .vite / 临时目录
    ⚠ 注意：frontend/dist 是生产构建产物（后端托管页面用），**绝不能清理**；
    .pytest_cache 保留（测试需要）。误删 dist 会导致页面无法访问（历史事故）。
    数据保留：估值仅保留近 2 年（初始3年+日度刷新，2年前历史价值低）
    """
    import shutil
    from pathlib import Path

    from app.core.config import BACKEND_DIR, PROJECT_ROOT

    removed = 0
    for d in list(BACKEND_DIR.rglob("__pycache__")):
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
    # 2026-12-16 全量审查修：原列表含项目外绝对路径 G:/workagent1/.tmp —— 每日 3:00 会删别的任务的临时文件；改项目内 .tmp
    for p in [PROJECT_ROOT / "frontend" / "node_modules" / ".vite", PROJECT_ROOT / ".tmp"]:
        if p.exists():
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            removed += 1

    # 数据保留：估值清理 2 年前
    try:
        from datetime import timedelta

        from sqlalchemy import delete

        from app.core.database import SessionLocal
        from app.models.enhance import ValuationDaily

        cutoff = (dt.date.today() - timedelta(days=730)).isoformat()
        db = SessionLocal()
        try:
            result = db.execute(delete(ValuationDaily).where(ValuationDaily.trade_date < cutoff))
            db.commit()
            if result.rowcount:
                logger.info("清理过期估值 %d 行（< %s）", result.rowcount, cutoff)
                removed += 1
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("估值清理失败: %s", exc)

    logger.info("缓存与数据清理完成：处理 %d 项", removed)


def job_backup() -> None:
    """每日 03:30：数据库在线备份（保留最近 7 份）。"""
    _safe("数据库备份", _run_backup)


def job_risk_snapshot() -> None:
    """交易日 15:50：权益快照 + 回撤/单日亏损预警（P0 风控）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过风控快照")
        return
    _safe("风控权益快照", _run_risk_snapshot)


def _wecom_push(title: str, content: str) -> None:
    """多渠道推送（企业微信 + 个人微信 PushPlus/Server酱/WxPusher，未配置则跳过）。"""
    from app.services.push_service import push_message

    try:
        push_message(title, content)
    except Exception as exc:  # noqa: BLE001
        logger.warning("推送失败 %s: %s", title, exc)

def _run_risk_snapshot() -> None:
    from app.services.risk_service import snapshot_equity

    result = snapshot_equity()
    logger.info(
        "风控快照 %s: 权益 %.2f 单日 %+.2f%% 回撤 %+.2f%% 预警=%s",
        result["trade_date"], result["equity"], result["daily_pnl_pct"],
        result["drawdown_pct"], result["warnings"],
    )
    if result.get("warnings"):
        _wecom_push(
            "🛡 风控预警",
            f"{result['trade_date']} 权益 {result['equity']:.0f} | 单日 {result['daily_pnl_pct']:+.2f}% "
            f"| 回撤 {result['drawdown_pct']:+.2f}%\n触发 {result['warnings']}，按纪律降仓控制回撤。",
        )


def job_market_struct() -> None:
    """交易日 16:20：市场结构数据（龙虎榜/北向/概念热度，P1）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过市场结构采集")
        return
    _safe("市场结构采集", _run_market_struct)


def _run_market_struct() -> None:
    from app.services.fetch_market_struct_service import update_market_struct

    result = update_market_struct()
    logger.info("市场结构采集完成: %s", result)


def job_trap_data() -> None:
    """交易日 16:35：P2 排雷数据采集（涨停池/同花顺热点/解禁/质押）。

    ⚠️ 涨停四池**必须显式传当日**（交易日历口径）—— 见 `_today_iso()`。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过排雷数据采集")
        return
    _safe("排雷数据采集", _run_trap_data)


def job_zt_pool_backfill() -> None:
    """交易日 20:10：涨停四池**当日**兜底补采（幂等 upsert）。

    为什么必须有：16:35 那次若撞上数据源未定稿/网络抖动，当日池就缺一天，
    而官方四池是情绪（官方炸板率/晋级率微调）、连板梯队、分层晋级率的**口径来源**
    ⇒ 缺一天就污染一天（2026-09-21 官方池实测整日缺失，屏上梯队退回显示 09-18）。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过涨停池兜底补采")
        return
    _safe("涨停池当日兜底补采", _run_zt_pool_backfill)


def job_emotion_daily() -> None:
    """交易日 20:15：情绪指标落库（赚钱效应趋势/决策摘要的历史数据积累）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过情绪落库")
        return
    _safe("情绪落库", _run_emotion_daily)


def _count_emotion_rows(trading_date: str) -> int:
    """当日 `emotion_daily` 行数（缺行可观测用 · **只读**）。

    口径取**当日**（`trading_date`），**不**取 `result['trade_date']` —— 后者在错位/过期时
    指向**别的日子**，拿它的行数会正好掩盖「今日没有行」这一事实本身。
    """
    from sqlalchemy import func

    from app.core.database import SessionLocal
    from app.models.emotion import EmotionDaily

    db = SessionLocal()
    try:
        return int(
            db.query(func.count(EmotionDaily.id))
            .filter(EmotionDaily.trade_date == trading_date)
            .scalar()
            or 0
        )
    finally:
        db.close()


def _run_emotion_daily() -> None:
    from app.services.emotion_service import calc_emotion, save_emotion_if_ready

    result = calc_emotion()
    # 当日数据未就绪保护（宁缺毋滥）：calc_emotion 取最新 K 线交易日，
    # 若早于今日（当日 K 线未入库，如 15:45 早于 15:35 日K补完）→ 跳过，
    # 避免用昨日数据覆盖今日正确情绪记录。调度已改 20:15，此处为兜底。
    # 2026-09-29 DSH（⑤＋⑦ 收敛）：判据**唯一真源** = save_emotion_if_ready（与 /emotion/today
    # 路由同一函数），不再内联重复一份。
    reason: dict = {}
    if not save_emotion_if_ready(result, reason_out=reason):
        # 缺行可观测（2026-10-04 r513 · 派单 `20261004-0850` §一.1）：把「当日该有行而没有」
        # 落成**程序可读**的一行，复用**既有的 data-<date>.log 面**（不另造第二套台账），
        # 由 `heartbeat_service` 解析进 `/heartbeat/overview.emotion_gap` —— 从而与
        # 「今日非交易日／本就没跑」区分开（那两种情形**压根执行不到本段**）。
        # **闸判定一字未动**：本条只把拒绝结果显形，拒仍是拒（宁缺毋滥）。
        _today = dt.date.today().isoformat()
        logger.info(
            "情绪落库缺行 date=%s rows=%d reason=%s legu_snapshot_date=%s rejected_trade_date=%s",
            _today, _count_emotion_rows(_today),
            reason.get("reason") or "unknown",
            reason.get("legu_snapshot_date") or "-",
            result.get("trade_date") or "-",
        )
        return
    if result.get("trade_date"):
        logger.info(
            "情绪落库 %s: score=%s phase=%s prev涨停表现=%s",
            result.get("trade_date"), result.get("emotion_score"),
            result.get("emotion_phase"), result.get("prev_limit_up_avg_pct"),
        )


def _run_trap_data() -> None:
    from app.services.fetch_pledge_service import update_pledge_data
    from app.services.fetch_unlock_service import update_unlocks
    from app.services.fetch_zt_service import update_zt_pools

    result = {}
    for name, fn in (
        ("涨停池/同花顺热点", lambda: update_zt_pools(_today_iso())),
        ("限售解禁", lambda: update_unlocks(days=60)),
        ("股权质押", lambda: update_pledge_data()),
    ):
        try:
            result[name] = fn()
        except Exception as exc:  # noqa: BLE001
            logger.exception("%s 更新失败: %s", name, exc)
            result[name] = {"error": str(exc)}
    logger.info("排雷数据采集完成: %s", result)
    # 解禁高冲击推送
    try:
        from app.services.unlock_service import get_unlock_warnings
        unlock = get_unlock_warnings(days=30)
        if unlock.get("high_count"):
            top = "、".join(f"{u['name']}({u['ratio']:.0f}%)" for u in (unlock.get("top") or [])[:5])
            _wecom_push("🔓 解禁提醒", f"未来 30 天高冲击解禁 {unlock['high_count']} 批：\n{top}\n⚠ 解禁前后波动加大，持仓者注意仓位管理。")
    except Exception as exc:  # noqa: BLE001
        logger.warning("解禁推送失败: %s", exc)


def _run_zt_pool_backfill() -> None:
    """20:10 兜底：只补「涨停四池 + 同花顺热点/揭秘」，不重复跑解禁/质押。"""
    from app.services.fetch_zt_service import update_zt_pools

    result = update_zt_pools(_today_iso())
    logger.info("涨停池当日兜底补采完成: %s", result)


def _run_backup() -> None:
    from app.services.backup_service import backup_now

    backup_now()


def job_minute_archive() -> None:
    """每日 15:40：分钟线采集（全市场前 200 只），并清理过期分钟线。

    🔴 2026-09-14 老大拍板「停」：采集那一句已停用（理由同 `job_intraday`，见其 docstring）；
    **「分钟线清理」保留** —— 无害，且停采后正好让它把存量瘦下去。
    """
    if not is_trade_day():
        return
    # _safe("分钟线归档", lambda: update_minute_kline(freq="5", limit=200))   # 🔴 停用，见 docstring
    _safe("分钟线清理", _cleanup_minute)


def _cleanup_minute() -> None:
    """只保留最近 30 个自然日的分钟线，防止库膨胀。"""
    from sqlalchemy import delete

    from app.core.database import SessionLocal
    from app.models.kline import KlineMinute

    cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    db = SessionLocal()
    try:
        result = db.execute(delete(KlineMinute).where(KlineMinute.trade_time < cutoff))
        db.commit()
        logger.info("分钟线清理完成，删除 %d 行（< %s）", result.rowcount, cutoff)
    finally:
        db.close()


def job_tail_screen() -> None:
    """交易日 14:30：盘尾宝预生成（收盘前综合选股），结果供前端/推送使用。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘尾宝")
        return
    _safe("盘尾宝预生成", _run_tail)
    # 站内推送盘尾宝结果（写入预警记录）
    _safe("盘尾宝推送", _push_tail)


def job_microdragon_screen() -> None:
    """交易日盘后：微龙战法自动选股（原页面触发生成，2026-10-28 老大令加定时调度作交叉验证对照组）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过微龙战法")
        return
    _safe("微龙战法自动选股", _run_microdragon)


def _run_microdragon() -> None:
    """运行微龙战法选股（产业研究视角精选），结果写 dragon_pick。"""
    from app.services.microdragon_service import run_micro_dragon

    result = run_micro_dragon(limit=10, bg=False)
    logger.info("微龙战法选股完成：status=%s", result.get("status"))


def job_rebound_screen() -> None:
    """交易日盘后：A杀反抽自动选股（原页面触发生成，2026-10-28 老大令加定时调度作交叉验证对照组）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过A杀反抽")
        return
    _safe("A杀反抽自动选股", _run_rebound)


def _run_rebound() -> None:
    """运行龙头超跌反弹战法选股，结果写 rebound_watch/trigger。"""
    from app.services.rebound_service import run_rebound

    result = run_rebound(limit=20, bg=False)
    logger.info("A杀反抽选股完成：status=%s", result.get("status"))


def _run_tail() -> None:
    """运行盘尾宝综合选股，结果写入 reports 缓存目录供前端秒开。"""
    import json
    from pathlib import Path

    from app.core.config import DATA_DIR
    from app.services.tail_service import run_tail_screen

    out_dir = DATA_DIR / "tail"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = run_tail_screen(limit=10)
        (out_dir / f"tail_{dt.date.today().isoformat()}.json").write_text(
            json.dumps(result, ensure_ascii=False), encoding="utf-8"
        )
        logger.info("盘尾宝综合选股完成：%d 只", len(result.get("results") or []))
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝生成失败: %s", exc)
        # 2026-12-16 全量审查修：原实现吞掉异常 ⇒ _safe 当成功、不告警、盘尾宝空天静默。
        raise


def _push_tail() -> None:
    """把盘尾宝结果写入预警记录（站内可见）。"""
    import json
    from pathlib import Path

    from app.core.config import DATA_DIR

    f = Path(DATA_DIR / "tail" / f"tail_{dt.date.today().isoformat()}.json")
    if not f.exists():
        return
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return

    from app.core.database import SessionLocal
    from app.models.alert import AlertRecord
    from app.services.push_service import push_message

    results = data.get("results") or []
    if not results:
        return
    db = SessionLocal()
    try:
        content = "盘尾宝精选 " + "、".join(
            f"{r.get('name')}({r.get('composite_score')}分)" for r in results[:6]
        )
        # 2026-12-10（b25 推送分档）：档位提示
        try:
            from app.services.strategy_tier import push_hint

            tail_hint = push_hint("tail")
            if tail_hint:
                content = content + "\n" + tail_hint
        except Exception:  # noqa: BLE001
            pass
        db.add(
            AlertRecord(
                rule_id=0,
                ts_code="000000.SH",
                content=content,
                triggered_at=dt.datetime.now(),
                status="sent",
            )
        )
        db.commit()
        logger.info("盘尾宝站内推送完成: %s", content)
    finally:
        db.close()

    # 多渠道推送（企业微信 + 个人微信）：尾盘宝结果 + 参考价位
    try:
        lines = [f"🌙 盘尾宝 {dt.date.today().isoformat()}｜收盘前综合选股："]
        for r in results[:6]:
            entry = r.get("entry") or []
            entry_s = f"{entry[0]}~{entry[1]}" if len(entry) >= 2 else "--"
            stop = r.get("stop") or "--"
            conf = {"强": "🔥", "中": "⭐", "弱": "👀"}.get(r.get("confidence"), "")
            lines.append(
                f"{conf} {r.get('name')}（{r.get('symbol')}）综合 {r.get('composite_score')}分"
            )
            lines.append(f"    参考买入 {entry_s} · 止损 {stop}")
        lines.append("")
        lines.append("⚠ 尾盘布局按纪律执行：到价分批、破止损离场。")
        push_message("盘尾宝", "\n".join(lines))
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝多渠道推送失败: %s", exc)


@task_logged("进化核验")
def job_evolution_check() -> None:
    """每日 09:20（早盘宝前）：核验早盘宝 morning 进化状态，推送到微信提醒。

    # 背景（2026-08-26）：早盘宝曾被 master 判淘汰(evolution_skill 里 morning 淘汰 w=0.3)
    # 导致整组剔除无推送。剔除早期污染后，需持续核验 morning 是否回到正常状态。
    # 本次核验：读 evolution_skill 里当前环境的 morning 状态/权重——
    #   - 若仍"淘汰"/权重<0.5：推送告警，提示早盘宝可能被误淘汰（需人工介入）
    #   - 否则推送正常确认（早盘宝进化健康）
    # 幂等：push_message 内部按"同日同标题 6h"去重。
    """
    # 交易日守卫（2026-09-25 补）：本 job 排在 mon-fri 09:20，但**假期工作日**也满足 mon-fri。
    # 无守卫时假期会推「早盘宝进化健康，今日正常推送」——而当天 morning_screen 有守卫、根本不跑，
    # 等于把「没有」说成「有」。与其余 job 同款写法，且必须在任何 DB 查询/推送之前。
    if not is_trade_day():
        logger.info("今日非交易日，跳过进化核验推送")
        return
    try:
        from sqlalchemy import select

        from app.core.database import SessionLocal
        from app.models.evolution import EvolutionSkill
        from app.services.market_environment_service import get_market_environment
        from app.services.push_service import push_message

        # 当前环境
        env = "全部"
        try:
            env = get_market_environment().get("env", "全部")
        except Exception:  # noqa: BLE001
            pass

        db = SessionLocal()
        try:
            row = db.execute(
                select(EvolutionSkill)
                .where(
                    EvolutionSkill.strategy_type == "morning",
                    EvolutionSkill.skill_key == "all",
                    EvolutionSkill.environment == env,
                )
            ).scalar_one_or_none()
            # 精确环境查不到则回退（原写「全部」，但表里只有 熊/牛/震荡 三行 ⇒ scalar_one_or_none 必抛
            # MultipleResultsFound，被外层吞掉连「淘汰告警」也不发）。改成取权重最差的一行（保守告警）。
            if row is None:
                rows = db.execute(
                    select(EvolutionSkill)
                    .where(
                        EvolutionSkill.strategy_type == "morning",
                        EvolutionSkill.skill_key == "all",
                    )
                ).scalars().all()
                # 2026-12-16 交叉验证修：NULL weight 在 SQLite ASC 排最前会遮蔽 0.3 的淘汰行；
                # 优先挑 status=="淘汰" 的，其次按 weight 升序（NULL 排最后）。
                if rows:
                    aborted_rows = [r for r in rows if r.status == "淘汰"]
                    if aborted_rows:
                        row = aborted_rows[0]
                    else:
                        row = sorted(rows, key=lambda r: (r.weight is None, r.weight if r.weight is not None else 9e9))[0]
        finally:
            db.close()

        status = row.status if row else "无记录"
        weight = row.weight if row else None
        sample = row.sample_count if row else 0
        wr = row.win_rate_3d if row else None
        aborted = (status == "淘汰") or (weight is not None and weight < 0.5)

        if aborted:
            _notify_agent(
                "⚠ 早盘宝进化告警",
                f"morning 在 {getattr(row, 'environment', env) if row is not None else env} 环境状态为「{status}」(权重 {weight})，低于 0.5 会被整组剔除，"
                f"早盘宝今日可能无推送！\n样本 {sample}，3日胜率 {wr}%。\n请核对 evolution_skill 与"
                " strategy_evolution 数据是否被早期批次污染（见 knowledge/troubleshooting/2026-08-26-morning-empty.md）。",
                kind="alert",
            )
        else:
            # 2026-12-11（b26 推送总账）：健康时**不再推送**，只记日志。
            # 依据：近 7 天「早盘宝进化核验」5/5 全推且内容恒为「健康」，属无事也报；
            # 真正需要人看的是上面的 aborted 分支（会剔除整组）。
            logger.info(
                "进化核验通过（不推送）: morning %s 状态=%s 权重=%s 样本=%s 3日胜率=%s%%",
                env, status, weight, sample, wr,
            )
        logger.info("进化核验推送：morning %s 状态=%s 权重=%s", env, status, weight)
    except Exception as exc:  # noqa: BLE001
        logger.warning("进化核验失败: %s", exc)


# ---------------------------------------------------------------------------
# 延时工作到期提醒（2026-08-26 建立）
# 数据源：knowledge/schedule.md 的"延时工作"表。到期项结构一致，缺一不可。
# 由 job_due_reminder 每日 09:15 读取，due_date==今天 且 pending → 推送微信提醒。
# 完成后将对应项 status 改为 done，届时不再提醒。
# ---------------------------------------------------------------------------
_DUE_ITEMS: list[dict] = [
    {
        "id": "D1",
        "title": "两级进化架构 Phase 4 按板块回放参数进化（数据门槛）",
        "detail": "Phase 0-3/5 已上线。Phase 4 按板块回放：自动激活阈值 = 某(板块×策略)回填样本≥30（2026-09-26 DSH 裁定取「口径B：仅 PARAM_GRID 有参可调的策略」）。**2026-10-09 更正（DSH 亲验）**：本条原写「① 代码层 strategy_evolve_params.evolve_parameters() 仍无 board 维度 ⇒ 按板块回放参数进化未实现」——**该描述已过期** ✗：实测 `backend/app/services/strategy_evolve_params.py` **已含** `_board_dim_enabled()`（:64）、`_evolve_by_board()`（:575）与 `get_strategy_params(strategy_id, board, environment)`（:91）的 board 维度与「关闭态与改动前逐字节等价」设计 ✓，且 `strategy_parameter` 表**仍只有 `board='全部'`（2 行）** ⇒ 关闭态正确、**代码侧已完成、落地不激活** ✓。**落地时间不是 10-02** ✗ —— 那是文件 mtime；据 Claude 同日 15:52 产物件（`AI-Suggestions/2026-10-09-1552-phase4派单前提过期已实现已销项-claude.md`）与被销项的原单 `20260926-1215`：**该维度自 2026-09-26 就已落地并经验收销项** ✓。**教训（DSH 自责，与今日同族）**：**别拿代理指标当事实** —— 行数当内容 ✗、票数当完整 ✗、**mtime 当实现日期** ✗，三者都让我今晚各错一次。⇒ **Phase 4 现在唯一剩下的就是数据门槛**（口径B 最大组 24/30、`>=30` 组数 0）⇒ 不改代码，等样本。**教训（DSH 自责）**：发「实现 X」的派单前**先 grep X** —— 10-09 我曾据此发单 1540，被 Claude 当场核出「前提过期·已实现」并销项 ✓（与本日「写『出自某单』前先 grep」同族）。**2026-10-09 老大拍「顺延」**：due 10-12 → **10-23**（依据：口径B 最大组 24 已回填 22、还差 6，按历史累积约需 5–10 个交易日）。见 briefs/b18_two_level_evolution.md",
        "due_date": "2026-10-23",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "D8",
        "title": "投资理论落地批次（学习闭环 P0×5）",
        "detail": "①②③④⑤ 全部 done 并已于 8-31 21:42 部署上线；9-01 早盘宝情绪闸门首跑验证通过（回暖62分放行）。见 decisions/2026-08-29-investment-theory-study.md",
        "due_date": "2026-08-31",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "D9",
        "title": "Tushare 接入（免费档 1次/小时限频）",
        "detail": "全部 done 并已于 8-31 21:42 部署；9-01 21:05 首跑验证。2000分=200元/年：老大已定充值（进化理想 Q2-C），充值后 DSH 接线财务因子。见 decisions/2026-08-30-tushare-integration.md",
        "due_date": "2026-08-31",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "E1",
        "title": "进化理想·阶段0 基建（回放引擎+验证框架+三线达标线）",
        "detail": "9-07 批次 315d5c4 部署上线（回放引擎 4a8ab02 / 回测框架 / 三线达标线 23c4d02 / Tushare 接线），DSH 9-07 验收通过。Claude 任务12 ✅（382/382）；豆包设计稿 ✅；WorkBuddy 里程碑清单 ✅；老大 Tushare 充值 ✅。财务因子接线=任务13（9-08 已派，独立立项）。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-09-07",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "E2",
        "title": "进化理想·阶段1 跑量（回放批量+因子补全）",
        "detail": "**2026-09-26 收口（DSH 亲验）**：① Tushare 财务因子接线 ✅（financial_factor_service.py + financial_factor 表 69,632 行 + ic_check_financial.py）② 进化加显著性门槛 ✅（factor_admission.py：|t|≥2 ∧ p<0.05 ∧ 1/3/5 日同向，含测试）③ 回放跑量 ⟳ 转常驻任务（strategy_evolution_replay 24 截面 / 120,358 行 / 08-17~09-17，由命令任务「E2 影子库日增量 21:40」每交易日 +1 截面，纯本地零额度）；完成判据=回放前沿追平面板可用前沿（现落后 5 个交易日）并入 E3（10-12）检查点。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-09-21",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "E3a",
        "title": "进化理想·阶段2a 模拟盘启动（不依赖三线达标）",
        "detail": "**【2026-10-13 老大拍「拆」】**：本条原为单一里程碑 `E3`（due 10-12 已逾期），实测**卡住的是『三线逼近达标线』**（受 P0 数据合格线约束），而**『模拟盘启动』不依赖达标、可独立推** ⇒ 拆为 **E3a（本条目）＋ E3b（三线达标）**。拆分依据：昨晚 E3 的**工程侧已到位**（真样本外切分 **PASS**、台账口径 `['真样本外']`）⇒ 工程不是瓶颈，达标才是。回放样本喂进化；三线仪表盘+进化引导 UI 上线；模拟盘启动（样本外回测达标=准入）。见 decisions/2026-09-01-evolution-ideal-plan.md **2026-10-10 计划调整（DSH 提案 · 老大当日评审触发）**：E3 的 Gate 改为「**连续 4 周记分卡无缺项、无『数据不干净』标记**」；在此之前先过 **P0 数据合格线**（见新条目 P0-DQ）。计划调整全文：vault `01-Projects/Active/stock-tool/knowledge/decisions/2026-10-10-进化计划调整-数据合格优先-dsh.md` **2026-10-11 进展（DSH）**：① **真样本外切分已决定激活** —— 排查三段：机器（`app/services/oos_split.py`，purged+embargo）与接线（`strategy_evolve_params.py:385` 切出 search_dates/oos_holdout）**本就齐备**，真因只是开关未开（`oos_split.py:18-20` 明文「激活与否只由 DSH 决定」）⇒ 已置 `E3_TRUE_OOS_SPLIT=1` 于 `watchdog.py:_launch_service()` 的 env（连同安全依据与回滚写在旁边）⇒ **已生效（2026-10-11 13:46 亲验：8765 pid 17972→15784、watchdog.log 13:46:42 新增 launching 行、restart 四步 rc 全 0、health ok）；待 2026-10-11 20:50 核进化日志「真样本外切分 …」**；只读试算（120 日窗）：H=1 ⇒ 训练 83/测试 36、H=3 ⇒ 81/36、H=5 ⇒ 79/36 ⇒ 切分不退化、训练段远大于 min_samples=10 ⇒ 不打穿。② **四件套的第四件（PBO/DSR 折减）原先是「已决定但从未实现」** ⇒ 已实现 `app/services/overfit_deflate.py`（DSR 闭式，Bailey & López de Prado 2014；口径随数落盘；自检绿 1＋必红 2）并接进记分卡 ✓。**仍缺的关键输入 = 各线 Sharpe**（三线接口只给 er_net，非 SR）⇒ 已在记分卡里明写，不编数 ✓。③ 真样本外的**生效验证点** = 下次进化日志出现「真样本外切分 <策略>：H=.. 训练=.. 测试=.. purge=..」。**⇒ E3 的工程部分今日已推到位；剩余取决于①重启生效 ②各线 SR 输入（可复算判据见记分卡）** ✓。",
        "due_date": "2026-10-16",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E3b",
        "title": "进化理想·阶段2b 三线逼近达标线（受 P0 数据合格线约束）",
        "detail": "**【2026-10-13 老大拍「拆」】**：本条与 **E3a（模拟盘启动）** 同源（原单一里程碑 `E3`，due 10-12 已逾期）。本条目**只承载受数据门约束的那一半**：三线逼近达标线 —— 其 Gate ＝「连续 4 周记分卡无缺项、无『数据不干净』标记」，且**须先过 P0 数据合格线（`P0-DQ`, due 2026-10-31）**。回放样本喂进化；三线仪表盘+进化引导 UI 上线；模拟盘启动（样本外回测达标=准入）。见 decisions/2026-09-01-evolution-ideal-plan.md **2026-10-10 计划调整（DSH 提案 · 老大当日评审触发）**：E3 的 Gate 改为「**连续 4 周记分卡无缺项、无『数据不干净』标记**」；在此之前先过 **P0 数据合格线**（见新条目 P0-DQ）。计划调整全文：vault `01-Projects/Active/stock-tool/knowledge/decisions/2026-10-10-进化计划调整-数据合格优先-dsh.md` **2026-10-11 进展（DSH）**：① **真样本外切分已决定激活** —— 排查三段：机器（`app/services/oos_split.py`，purged+embargo）与接线（`strategy_evolve_params.py:385` 切出 search_dates/oos_holdout）**本就齐备**，真因只是开关未开（`oos_split.py:18-20` 明文「激活与否只由 DSH 决定」）⇒ 已置 `E3_TRUE_OOS_SPLIT=1` 于 `watchdog.py:_launch_service()` 的 env（连同安全依据与回滚写在旁边）⇒ **已生效（2026-10-11 13:46 亲验：8765 pid 17972→15784、watchdog.log 13:46:42 新增 launching 行、restart 四步 rc 全 0、health ok）；待 2026-10-11 20:50 核进化日志「真样本外切分 …」**；只读试算（120 日窗）：H=1 ⇒ 训练 83/测试 36、H=3 ⇒ 81/36、H=5 ⇒ 79/36 ⇒ 切分不退化、训练段远大于 min_samples=10 ⇒ 不打穿。② **四件套的第四件（PBO/DSR 折减）原先是「已决定但从未实现」** ⇒ 已实现 `app/services/overfit_deflate.py`（DSR 闭式，Bailey & López de Prado 2014；口径随数落盘；自检绿 1＋必红 2）并接进记分卡 ✓。**仍缺的关键输入 = 各线 Sharpe**（三线接口只给 er_net，非 SR）⇒ 已在记分卡里明写，不编数 ✓。③ 真样本外的**生效验证点** = 下次进化日志出现「真样本外切分 <策略>：H=.. 训练=.. 测试=.. purge=..」。**⇒ E3 的工程部分今日已推到位；剩余取决于①重启生效 ②各线 SR 输入（可复算判据见记分卡）** ✓。",
        "due_date": "2026-11-13",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E4",
        "title": "进化理想·阶段3 模拟验证（模拟盘 1-2 月+实盘导入通道）",
        "detail": "模拟盘验证每线达标→升小资金实盘；实盘导入通道开发（老大上传实盘数据）；组合资金层贯穿。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-11-27",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E5",
        "title": "进化理想·阶段4 实盘+ML（小资金实盘 3 个月+LightGBM）",
        "detail": "实盘验证三线目标；LightGBM 排序模型；按 Q1 系统级目标整体验收（年度60%及格/80%达标）。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-12-01",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E6",
        "title": "前端关键路径 E2E 基建（Playwright 冒烟）",
        "detail": "Claude 任务14：webapp-testing 落地——主页/早盘宝/尾盘宝/选股器/进化理想 5 条关键路径 E2E 冒烟。**2026-09-26 收口（DSH 亲验）**：任务14 交付 7d393d6 已随 9-07 批次上线；资产现取 = smoke_test.py 覆盖 6 条路径 + backstop 33 场景 + 33 基线（9-14 记 28/23）⇒ 9-14 改判的「基线维护+场景扩容」已闭环；欠账仅「最近一次活体全跑」⇒ 09-28 交易日补跑并落报告。见 decisions/2026-09-01-team-skills-audit.md",
        "due_date": "2026-09-21",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "E7",
        "title": "退潮日尾盘宝收紧（统一情绪强度计）",
        "detail": "9-03 复盘老大拍板：情绪强度计 0-100（五阶段+1进2晋级率+NH-NL+跌停家数合成）；尾盘宝三档收紧 40/25/15；早盘宝接入同一强度计。Claude 任务17。见 03-Knowledge/How-To/vibe情绪周期进阶指标.md。**2026-09-14 台账收口：任务17 ✅ 已验收 7fcbf8d 并随 9-07 批次部署上线（代码亲验 emotion_service.py:709 calc_emotion_intensity / tail_service.py:519,703 三档收紧 / morning_service.py:157 早盘宝改读统一强度计）⇒ 状态改 done，不再每日提醒；C/D 历史落库并入 E2**",
        "due_date": "2026-09-14",
        "remind_time": "09:15",
        "status": "done",
    },
    {
        "id": "P0-DQ",
        "title": "数据合格线（P0 总纲 · 先证明数据干净，再谈收益结论）",
        "detail": "**2026-10-10 计划调整新增（DSH 提案 · 老大当日评审触发）**。判据：**先证明数据/量具干净，再谈任何正负收益结论** —— 因为实测出两类真缺陷：①2026-10-08 全市场 kline_daily 的 pct_chg/pre_close 整列 NULL（5,557/5,557，依赖涨跌幅的链路当天静默失效）；②ETF 代码被算两次（symbol_to_ts_code 把非北交所码默认落 .BJ ⇒ margin_detail 同一只票两行，跨 29 个交易日重复 17,015 行）。⇒ 坏数据得出的负结论与正结论**同样不可信**。五项：P0-1 数据缺陷全库清查（按上述两种形状 + 『以为缺其实不缺』，实证 float_share 只有 11/5573 为空）；P0-2 三线读数接进每天自动核验（治『9-10 后无人更新』）；P0-3 口径冻结前置清单（真样本外切分 / 印花税修正影响 / 回放日报修好或停用）；P0-4 早盘宝·尾盘宝每天写决策理由行；P0-5 定时任务合并归档（2026-10-10 已停用 cron 端两颗重复核验，零删除）。**Gate = 产出一份『数据合格证书』（日期+已查项+已知残留+每处复算命令）⇒ 此后任何收益结论必须引用它**。**2026-10-10 老大拍板「设」：该前置已生效**，制度落 `AGENTS.md` DQ-1/DQ-2（升版 v1.8.88），豁免须逐项留痕。。见 decisions/2026-10-10-进化计划调整-数据合格优先-dsh.md",
        "due_date": "2026-10-31",
        "remind_time": "09:15",
        "status": "pending",
    },

]


_SCHEDULE_MD_PATH = Path(r"G:\workagent1\stock-tool\knowledge\schedule.md")


def _parse_schedule_status(cell: str) -> str:
    """从 schedule.md 状态单元格提取 done / pending / unknown。

    单元格是人类散文（如「Phase 0-3 + Phase 5 done；Phase 4 pending（数据门槛）」），
    规则：含 pending → pending（部分完成按未完成计，与提醒语义一致）；
    否则含 done/✅ → done；都没有 → unknown（交人工核对，不猜）。
    """
    text = cell.replace("*", "").strip().lower()
    if "pending" in text:
        return "pending"
    if "done" in text or "✅" in cell:
        return "done"
    return "unknown"


def _parse_schedule_delayed() -> dict:
    """解析 schedule.md「延时工作」表 → {id: {status, due_date}}。"""
    path = _SCHEDULE_MD_PATH
    items: dict = {}
    if not path.exists():
        return items
    in_section = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_section = "延时工作" in line
            continue
        if not in_section or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        # 2026-10-12 DSH 修：原口径 `[A-Z]\d+` **只认 D1/E7 这种形状** ⇒ 台账里 `P0-DQ` 这类
        # 带连字符的 id **被整行跳过** ⇒ 校验永远报「P0-DQ 在 schedule.md 缺失」，而它其实**就在表里**。
        # 2026-10-13 再修（**同一处第三次**）：`P0-DQ` 修好后，`E3` 拆成 `E3a`/`E3b` ⇒ 小写后缀**又认不出**，
        # 报「E3b 在 schedule.md 缺失」而它就在表里。⇒ **一次把口径写足，别再逐个补**：
        #   id = 大写字母开头，可含数字、可含小写后缀、可含「-」段（`D1`／`E3a`／`P0-DQ` 全收）。
        #   表头（`项`，CJK）与分隔行（`---`）仍被排除；其他形状一律跳过（**不猜**）。
        if len(cells) < 4 or not re.fullmatch(r"[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*", cells[0]):
            continue
        items[cells[0]] = {
            "status": _parse_schedule_status(cells[2]),
            "due_date": cells[3],
        }
    return items


def check_due_items_sync() -> list:
    """校验 _DUE_ITEMS（硬编码提醒清单）与 schedule.md（权威台账）是否一致。

    背景（2026-09-09）：E1 已完成但两处台账未同步 → 每日假逾期提醒。
    返回问题描述列表，空列表 = 一致。
    """
    issues: list = []
    sched = _parse_schedule_delayed()
    if not sched:
        return [f"schedule.md 未解析到延时工作行（路径 {_SCHEDULE_MD_PATH}）"]
    for it in _DUE_ITEMS:
        sid = it["id"]
        row = sched.get(sid)
        if row is None:
            issues.append(f"{sid} 在 schedule.md 缺失（_DUE_ITEMS 有）")
            continue
        if row["due_date"] != it["due_date"]:
            issues.append(
                f"{sid} due_date 不一致：_DUE_ITEMS={it['due_date']} / schedule.md={row['due_date']}"
            )
        if row["status"] == "unknown":
            issues.append(f"{sid} schedule.md 状态无法判定（请写清 done 或 pending）")
        elif row["status"] != it["status"]:
            issues.append(
                f"{sid} 状态脱节：_DUE_ITEMS={it['status']} / schedule.md={row['status']}"
            )
    return issues


@task_logged("到期提醒核验")
def job_due_reminder() -> None:
    """每日 09:15：核验延时工作清单，today 到期且 pending 的项目推送到微信提醒。

    保证准时：到期当日上午提醒，不遗漏延迟工作（见 knowledge/schedule.md）。
    通道：优先 dsh-weixin Bot（agent 主动提醒用户），未配置则回退 push_message(PushPlus)。
    幂等：push_message 按"同日同标题 6h"去重，重复触发不重复推送。
    """
    try:
        today = dt.date.today().isoformat()
        due = [
            it for it in _DUE_ITEMS
            if it["due_date"] == today and it["status"] == "pending"
        ]
        # 逾期兜底（2026-08-31 WorkBuddy 发现提醒盲区）：due_date < 今天 且 pending 的项
        # 一并推送"逾期 N 天"每日提醒——修复逾期项从提醒体系中永久静默的问题
        overdue = [
            it for it in _DUE_ITEMS
            if it["due_date"] and it["due_date"] < today and it["status"] == "pending"
        ]
        # 台账同步校验（2026-09-09）：_DUE_ITEMS 与 schedule.md 脱节会致假逾期提醒
        sync_issues = check_due_items_sync()
        if sync_issues:
            logger.warning("到期提醒-台账脱节 %d 项: %s", len(sync_issues), sync_issues)
        # 2026-12-11（b29 推送总账第二轮，老大批「按你推荐改」）：**逾期项只在周一汇总提醒**。
        # 依据：逾期项原为「每日提醒直至处理」⇒ 天天推（近 7 天 7/7），但逾期项本身不会一夜消失，
        # 每日重复只是噪音；改成周一统一报一次，今天到期的项（due）仍照常每天推。
        is_monday = dt.date.today().weekday() == 0
        if overdue and not is_monday:
            logger.info("到期提醒：%d 项逾期，非周一 ⇒ 只记日志不推送（周一汇总）", len(overdue))
            overdue = []
        if not due and not overdue and not sync_issues:
            logger.info("到期提醒：今日无到期项")
            return
        lines = []
        if due:
            lines.append(f"⏰ 今日到期延时工作（{today}）：")
            for it in due:
                lines.append(f"• {it['id']} {it['title']}（提醒 {it['remind_time']}）")
                lines.append(f"  {it['detail']}")
        if overdue:
            lines.append("⚠️ 逾期未完成（每日提醒，直至处理）：")
            for it in overdue:
                od = (dt.date.fromisoformat(today) - dt.date.fromisoformat(it["due_date"])).days
                lines.append(f"• {it['id']} {it['title']}（逾期 {od} 天）")
        if sync_issues:
            lines.append("⚠️ 台账脱节（_DUE_ITEMS 硬编码清单 vs schedule.md 权威台账，请回写同步）：")
            for s in sync_issues:
                lines.append(f"• {s}")
        lines.append("\n到期请执行，完成后更新 knowledge/schedule.md 状态为 done。")
        _notify_agent("到期提醒", "\n".join(lines))
        logger.info("到期提醒推送 %d 项到期 + %d 项逾期: %s",
                    len(due), len(overdue), [it["id"] for it in due + overdue])
    except Exception as exc:  # noqa: BLE001
        logger.warning("到期提醒失败: %s", exc)


# push_message 返回的**渠道**键（用于判"是否真有任一渠道发出去"）。
_PUSH_CHANNELS = ("wecom", "pushplus", "serverchan", "wxpusher")


def _push_any_success(res) -> bool:
    """`push_message` 的返回值里是否有**任一渠道**真实成功。

    ⚠️ 必须逐个渠道判，不能 `any(res.values())`：`push_message` 去重跳过时返回
    `{'deduped': True}` —— **根本没发**，却会让 `any()` 得 True（这正是"假已发送"的由来）。
    """
    return any((res or {}).get(ch) for ch in _PUSH_CHANNELS)


def _record_push_evidence(title: str, res) -> None:
    """推送**无渠道成功**时落一条 evidence（JSONL 追加），供事后核对「哪条提醒没发出去」。

    落点 `DATA_DIR/push_failures.jsonl`（随 `STOCKTOOL_DATA_DIR` 隔离）；本身绝不影响主流程。
    """
    try:
        import json

        from app.core.config import DATA_DIR

        path = Path(DATA_DIR) / "push_failures.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(
                {"at": dt.datetime.now().isoformat(timespec="seconds"),
                 "title": title, "result": res},
                ensure_ascii=False,
            ) + "\n")
    except Exception as exc:  # noqa: BLE001
        logger.warning("落推送失败 evidence 失败: %s", exc)


def _notify_agent(title: str, content: str, dedup_suffix: str | None = None, kind: str = "notice") -> None:
    """agent 主动提醒用户：统一走 `push_message`（PushPlus）。

    🔴 2026-09-13 老大令「放弃掉微信端」后本函数只保留 PushPlus 单通道。
    ⚠️ 2026-09-14 DSH 修复：原文此处还留着一句
    `logger.info("... 微信Bot=%s ...", sent_via_bot, title)` —— **变量 `sent_via_bot` 的定义
    已随微信端一起被删，这行成了裸引用** ⇒ 它在 `try` 之外抛 `NameError`、被上层 catch
    记成「推送失败」，导致 **09:15 / 09:20 两轮日志假报推送失败**（实际 `push_message` 已执行成功）。
    **这类"假故障日志"比真故障更危险：它会掩盖真的推送坏掉。**
    ⇒ 已移除该引用；教训：**改通道时要 grep 变量名，不能只 grep 函数名**。

    🔴 2026-10-02 派单 §A2：原实现在 `try` **之外**无条件打印
    `agent提醒已发送（PushPlus）` —— 四渠道全 False、甚至 `{'deduped': True}`（根本没发）
    时都照打 ⇒ **日志永远说"已发送"，推送真坏了也看不出来**。现改为按 `res` 真实结果打印：
    有渠道成功才 INFO「已发送」；否则 ERROR ＋ 落 evidence。
    """
    try:
        from app.services.push_service import push_message

        # 2026-12-16 全量审查：传 kind="alert" 让 b25 的「连续≥7天降级」真正生效（原实现全仓无一处传）；
        # dedup_suffix 可选：同名标题的不同任务（如 ⚠ 定时任务异常）按任务名分开去重，避免同日互相吞掉。
        res = push_message(title, content, dedup_suffix=dedup_suffix, kind=kind)
        logger.info("_notify_agent 推送结果: %s", res)
    except Exception as exc:  # noqa: BLE001
        logger.error("推送失败(push+): %s", exc)
        _record_push_evidence(title, {"error": repr(exc)})
        return
    if (res or {}).get("downgraded"):
        logger.info("agent提醒按降级规则静默（连续告警周报化）: %s", title)
        return
    if _push_any_success(res):
        logger.info("agent提醒已发送: %s", title)
    else:
        logger.error("agent提醒**未发出**（无任何渠道成功，deduped 也算未发）: %s | 结果=%s",
                     title, res)
        _record_push_evidence(title, res)



def job_concept_backfill() -> None:
    """定时增量补全概念板块成分股（每30分钟一批，直至覆盖全部）。

    已有 job_concept_refresh(21:00 daily_check) 兜底；本任务在 15:30-22:00 每30分钟
    补一批未覆盖板块——温和速率(每批20×0.8s)防封，增量跳过已采，8-28 前自然补全 504 个。
    """
    _safe("概念板块增量补全", _run_concept_backfill)


def _run_concept_backfill() -> None:
    if not is_trade_day():
        logger.info("非交易日，跳过概念板块增量补全（无新行情数据）")
        return
    try:
        from app.core.database import SessionLocal
        from app.services.concept_service import update_concept_members

        # 若当日已无未覆盖板块，跳过（省得空跑）
        db = SessionLocal()
        try:
            from sqlalchemy import select
            from app.models.concept import ConceptMember

            today = dt.date.today().isoformat()
            covered = db.execute(
                select(ConceptMember.concept_code).where(ConceptMember.trade_date == today).distinct()
            ).scalars().all()
            already = len(set(covered))
        finally:
            db.close()
        if already >= 500:  # 接近全覆盖（504），不再频繁补
            logger.info("概念板块已全覆盖(%d)，跳过增量补全", already)
            return
        result = update_concept_members(max_boards=20)
        logger.info("概念板块增量补全: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("概念板块增量补全失败: %s", exc)
        raise  # 2026-12-16 交叉验证修：不吞（否则 _safe 当成功、不告警）


def _run_concept_refresh() -> None:
    if not is_trade_day():
        logger.info("非交易日，跳过概念板块刷新（无新行情数据）")
        return
    try:
        from app.services.concept_service import run_concept_refresh

        result = run_concept_refresh()
        logger.info("概念板块刷新: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("概念板块刷新失败: %s", exc)
        raise  # 2026-12-16 交叉验证修：不吞


def _run_board_catchup(tag: str) -> None:
    """`concept_board` 写入窗口兜底（21:30 / 22:00 两窗共用）。

    🔴 失败**不许降级成 WARNING**：本函数存在的理由就是「21:00 那一次失败后当天再无第二次写盘」，
    补跑自己再静默失败 = 回到原病灶。故异常走 `logger.exception`（ERROR 级＋栈）。
    """
    try:
        from app.services.concept_service import run_board_catchup

        result = run_board_catchup()
        logger.info("概念板块写入窗口补跑[%s]: %s", tag, result)
    except Exception as exc:  # noqa: BLE001
        logger.exception("🔴 概念板块写入窗口补跑[%s]失败（当日可能仍为 0 行）: %s", tag, exc)
        raise  # 2026-12-16 交叉验证修：不吞


def job_concept_board_catchup_2130() -> None:
    """每日 21:30：`concept_board` 写入窗口**第一次**兜底（21:00 写不完整 ⇒ 重跑一次）。"""
    _safe("概念板块写入窗口补跑(21:30)", lambda: _run_board_catchup("21:30"))


def job_concept_board_catchup_2200() -> None:
    """每日 22:00：`concept_board` 写入窗口**末次**兜底（21:30 那次仍不足时再兜一次）。"""
    _safe("概念板块写入窗口补跑(22:00)", lambda: _run_board_catchup("22:00"))


def job_replay_label_backfill() -> None:
    """每日 20:20：回填回放样本的 1/3/5 日标签（E3 标签段，2026-09-26 接链）。

    # 背景（2026-09-26 DSH 派单 `20260926-1820`，我已亲验、无一处可证伪）：
    #   表 `strategy_evolution_replay` 12 万行 / 24 截面 `pct_*` **全表为空** —— 写入器
    #   `scripts/replay_shadow_write.py` 的 INSERT 只有 8 列、不含 `pct_*`；而能算标签的
    #   `replay_service.backfill_replay()` 当时**不在任何调度链上**（唯一调用者是手动 CLI
    #   `backend/scripts/replay_backtest.py:35`）⇒ 「回放喂进化」即使接上也会得 `n=0`。
    # 时点：20:20 —— K 线 20:00 落库之后（教训见 `AGENTS.md v1.8.72①`
    #   「任务时点必须晚于其数据源就绪刻」），且晚于 20:10 的 `zt_pool_backfill`，避开同库写锁。
    # ⚠ 与「样本写入刻」的真实关系（2026-09-26 据 `AI-Suggestions/2026-09-26-e3-replay-to-evolution-wiring-audit-cb.md`
    #   更正 —— 我初版注释写「日常只回填当日新增」，**与事实不符**）：新截面由**另一个**任务
    #   「E2 影子库日增量 **21:40**」（`scripts/dsh_replay_daily_increment.py`，见 `jobs.json`）写入，
    #   即**本 job 跑在样本写入之前**。这**不是时点错**：当天新写的样本，其 1/3/5 日收益需要
    #   **未来** K 线，当天跑必然「窗口未满」⇒ 本 job 的职责是回填**前一日及更早写入、窗口现已满**
    #   的样本（次日 20:20 跑时，昨日样本已有 1 根新 K 线 ⇒ 能填 `pct_1d`）。故排在 K 线就绪后、
    #   写锁空闲时即最优，**不必**挪到 21:40 之后（挪了只会空跑一次全表扫描）。
    # 静默契约（`v1.8.79②`）：「待回填 0 行」= **正常**，与「故障」显式区分、不告警。
    # 🔴 计数口径（`v1.8.79③`，2026-09-26 实测踩中）：`backfill_replay()` 的返回值是
    #   **「遍历到的候选行数」**，不是「真填上的行数」—— 实测有一批行（当日停牌/退市）
    #   **永远取不到前向收益**，判据守卫故意不写 ⇒ 它们每天都被重新遍历、每次都计入返回值。
    #   直接拿它当读数会报出「每天填 N 行」的假象（首次实测：报「已填 29 行」而全表
    #   非空计数**一行未变**）。⇒ 本 job 一律以**前后未填满行数的净减少量**为准。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过回放标签回填")
        return
    try:
        from sqlalchemy import or_

        from app.core.database import SessionLocal
        from app.models.replay import StrategyEvolutionReplay
        from app.services.replay_service import backfill_replay

        def _unfilled() -> int:
            """未填满行数（`pct_1d/3d/5d` 任一为空）。口径＝`select count(*)` 行数。"""
            db = SessionLocal()
            try:
                return (
                    db.query(StrategyEvolutionReplay)
                    .filter(
                        or_(
                            StrategyEvolutionReplay.pct_1d.is_(None),
                            StrategyEvolutionReplay.pct_3d.is_(None),
                            StrategyEvolutionReplay.pct_5d.is_(None),
                        )
                    )
                    .count()
                )
            finally:
                db.close()

        before = _unfilled()
        if before == 0:
            logger.info("回放标签回填：未填满 0 行（正常，无需回填）")
            return
        backfill_replay()
        after = _unfilled()
        net = before - after
        if net == 0:
            # 非故障：这些行是判据守卫「取不到值就不写」的正常残留（停牌/退市/次新无后续K线）
            logger.info(
                "回放标签回填：未填满 %d 行 → 净填 0 行（剩余 %d 行为取不到前向收益，"
                "判据守卫不写，属正常）", before, after,
            )
        else:
            logger.info("回放标签回填：未填满 %d 行 → 净填 %d 行（剩余 %d 行取不到值）",
                        before, net, after)
    except Exception as exc:  # noqa: BLE001
        logger.warning("回放标签回填失败: %s", exc)


def job_replay_eval() -> None:
    """每周五 21:50：回放 → 评估通道，落机读读数（E3 重定第 2 条，2026-09-26 接链）。

    # 为什么有这个 job（口径已重定，别再往权重面接）：
    #   老大 2026-09-26 18:5x 拍「重新定」：原口径「回放样本喂进化」**不成立**（进化三入口
    #   0/3 读回放表，唯一读者是手动 CLI）；DSH 裁定回放样本的正确用途是**校准「秤」
    #   （样本外对照/评估）**。⇒ 本 job **只做评估**：不碰进化主流程的权重面、
    #   也不让进化去读回放表（本单红线）。
    # 时点（周五 21:50）—— 逐条对齐数据源就绪刻（`AGENTS.md v1.8.72①`：
    #   任务时点必须晚于其数据源就绪刻）：
    #     ① 20:00 日 K 落库；② 20:20 回放标签回填（`job_replay_label_backfill`，1/3/5 日标签）；
    #     ③ 21:40 E2 影子库日增量（`scripts/dsh_replay_daily_increment.py`）写入新截面样本。
    #   ⇒ 21:50 跑时本周最后一批样本与标签都已在库；且 21:50 不在本机 23:00–08:00 静默窗内。
    #   周频足够：样本按交易日增量（净增约 1 截面/日），日内重跑无新信息。
    # 非交易日不跳过：纯读评估、幂等（同名 JSON 覆盖），非交易日跑只是复用同一批数据。
    # 阈值与判据出处随读数一并入 JSON（`app/services/replay_eval.py`），本 job 不自造阈值。
    """
    try:
        from app.services.replay_eval import run_eval

        reading = run_eval()
        w = reading.get("window") or {}
        logger.info("回放评估：窗口 %s ~ %s ｜ 判定 %s ｜ 机读 %s",
                    w.get("start"), w.get("end"), reading.get("verdict"),
                    reading.get("reading_path"))
        for line, d in (reading.get("lines") or {}).items():
            logger.info("  线 %s：样本外 n=%s 达标=%s %s",
                        line, d.get("n_test_total"), d.get("passed"),
                        "；".join(d.get("fail_reasons") or []) or "-")
    except Exception as exc:  # noqa: BLE001
        logger.warning("回放评估失败: %s", exc)


def job_decision_backfill() -> None:
    """每日 20:40：决策日志的**已实现收益回填**（派单 `20260928-1450` · MVP 第 2 件）。

    # 时点理由：20:40 —— 晚于 20:00 日 K 落库（`AGENTS.md v1.8.72①`「任务时点必须晚于其数据源
    #   就绪刻」），且避开 20:20 标签回填与 20:35 进化的同库写锁；早于 20:45 复盘推送
    #   ⇒ 当晚复盘就能读到当天的回填结果。
    # 纯本地：不耗 AI 额度（本 job 不调用任何模型）；唯一外部依赖是**基准指数日线**
    #   （本项目指数不落库、只能在线取），失败**不抛**、只记 `bench_missing` 并让 alpha 留空。
    # 静默契约（同 `job_replay_label_backfill`）：窗口未满的行**保持 pending** 是**正常态**，
    #   不是漏填 —— 新决策的 1/3/5 日收益本就需要未来 K 线，当天跑必然「窗口未满」。
    #   故本 job 的读数一律给**分类计数**（realized/void/still_pending），不报「共 N 行」当成绩。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过决策日志回填")
        return
    try:
        # 2026-10-10 DSH：**先把两宝当日选股写成决策行**再接回填 ——
        #   此前 append_decision() 除自己的单测外从未被生产代码调用 ⇒ decision_log 长期 0 行。
        #   幂等（同日同码同源先查后写）；失败不影响回填。
        try:
            from app.services.decision_log_bridge import append_picks_today

            append_picks_today()
        except Exception as _bridge_exc:  # noqa: BLE001
            logger.warning("决策桥调用失败（不影响回填）：%s", str(_bridge_exc)[:140])
        from app.services.decision_log_service import run_backfill

        r = run_backfill()
        if r["candidates"] == 0:
            logger.info(
                "决策回填：待回填 0 行（池 %d 行 pending 全在窗口内，正常，无需回填）",
                r["scanned"],
            )
            return
        logger.info(
            "决策回填：池 %d 行 pending → 候选 %d 行 ｜ 实现 %d · 作废 %d · 窗口未满 %d"
            " ｜ 基准缺失 %d ｜ 数据源 %s",
            r["scanned"], r["candidates"], r["realized"], r["void"],
            r["still_pending"], r["bench_missing"], r["data_src"] or "-",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策日志回填失败: %s", exc)
