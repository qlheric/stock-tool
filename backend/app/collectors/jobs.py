"""定时任务定义（被 scheduler.py 注册执行）。

所有任务都是无参函数，独立开启自己的数据库会话，可单独测试。
任务内所有异常必须捕获，避免影响调度器其它任务。
"""
import datetime as dt
import re
from pathlib import Path

from app.core.logging import get_logger
from app.services.fetch_service import (
    fix_kline_gaps,
    update_daily_kline,
    update_minute_kline,
)
from app.utils.trade_calendar import is_trade_day

logger = get_logger("jobs", "data")


def _safe(name: str, fn) -> None:
    """执行任务并捕获所有异常（调度器不应因单个任务崩溃）。"""
    try:
        logger.info("========== 任务开始: %s ==========", name)
        fn()
        logger.info("========== 任务结束: %s ==========", name)
    except Exception as exc:  # noqa: BLE001
        logger.exception("任务 %s 异常: %s", name, exc)


def job_pretrade() -> None:
    """盘前 08:30：拉取隔夜数据增量（日K近5日，供盘前浏览）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘前任务")
        return
    from app.services.fetch_service import fetch_daily_kline_safe

    _safe("盘前增量日K", lambda: fetch_daily_kline_safe(incremental_days=5))


def job_intraday() -> None:
    """盘中 09:30-15:00 每 3 分钟：分钟线 + 大单刷新 + 预警扫描。

    大单成交是盘中实时数据，过期即失效，随盘中任务持续刷新。
    """
    if not is_trade_day():
        logger.info("今日非交易日，跳过盘中任务")
        return
    now = dt.datetime.now().time()
    if not (dt.time(9, 30) <= now <= dt.time(15, 0)):
        logger.debug("非交易时段，跳过盘中任务")
        return
    _safe("盘中分钟线", lambda: update_minute_kline(freq="5", limit=100))
    _safe("盘中大单刷新", _run_big_deals_refresh)
    _safe("预警扫描", _run_alert_scan)
    _safe("日内熔断检查", _run_intraday_freeze)
    _safe("模拟盘止损检查", _run_sim_stop_check)
    _safe("持仓信号推送", _run_position_signal_push)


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
    from app.services.fetch_service import fetch_daily_kline_safe

    _safe("盘后增量日K", lambda: fetch_daily_kline_safe(incremental_days=5))
    _safe("盘后行业资金流", _run_industry_flows)
    _safe("盘后融资融券", _run_margin)
    _safe("盘后期货", _run_futures)
    _safe("盘后国际市场", _run_market)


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
            done = (
                db.query(EvolutionRound).filter(EvolutionRound.trade_date == today).first()
                is not None
            )
        finally:
            db.close()
        if done:
            logger.info("进化兜底跳过：今日进化已完成（evolution_round 已有 %s 记录），仅回填历史", today)
            try:
                from app.services.evolution_service import backfill_evolution

                backfill_evolution()
            except Exception as exc:  # noqa: BLE001
                logger.warning("兜底回填失败: %s", exc)
            return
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
                        fetch_daily_kline_safe(incremental_days=5)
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
        fetch_daily_kline_safe(incremental_days=5)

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

    # 新闻每天刷新前 300 只 + 清理 30 天前过期
    _safe("新闻时效刷新", lambda: update_news(limit=300, refresh=True))
    # 财务/估值每天刷新前 100 只（分 ~56 天轮完全市场，新财报/新估值自动追加）
    _safe("财务时效刷新", lambda: update_financial(limit=100, refresh=True))
    _safe("估值时效刷新", lambda: update_valuation(limit=100, refresh=True))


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
    ok = fail = 0
    for s in stocks:
        try:
            n = compute_and_store(s.ts_code)
            if n:
                ok += 1
        except Exception as exc:  # noqa: BLE001
            fail += 1
            logger.warning("指标计算失败 %s: %s", s.symbol, exc)
    logger.info("指标预计算完成：成功 %d，失败 %d（全市场 %d 只）", ok, fail, len(stocks))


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


def _run_morning() -> None:
    """运行早盘宝并推送结果。"""
    from app.services.morning_service import run_morning_screen

    result = run_morning_screen(limit=10)
    if not result.get("results"):
        logger.info("早盘宝：今日无入选股票")
        return

    # 站内推送（写入预警记录，前端可查）
    _push_morning_to_records(result)
    # 多渠道推送（企业微信 + 个人微信）
    _push_morning_notify(result)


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
    lines.append("⚠ 竞价推断仅供参考，开盘后结合实时盘面决策，止损优先。")
    try:
        push_message("早盘宝 " + result["date"], "\n".join(lines))
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝推送失败: %s", exc)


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
    for p in [PROJECT_ROOT / "frontend" / "node_modules" / ".vite", Path("G:/workagent1/.tmp")]:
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
    """交易日 16:35：P2 排雷数据采集（涨停池/同花顺热点/解禁/质押）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过排雷数据采集")
        return
    _safe("排雷数据采集", _run_trap_data)


def job_emotion_daily() -> None:
    """交易日 20:15：情绪指标落库（赚钱效应趋势/决策摘要的历史数据积累）。"""
    if not is_trade_day():
        logger.info("今日非交易日，跳过情绪落库")
        return
    _safe("情绪落库", _run_emotion_daily)


def _run_emotion_daily() -> None:
    import datetime as _dt

    from app.services.emotion_service import calc_emotion, save_emotion

    result = calc_emotion()
    # 当日数据未就绪保护（宁缺毋滥）：calc_emotion 取最新 K 线交易日，
    # 若早于今日（当日 K 线未入库，如 15:45 早于 15:35 日K补完）→ 跳过，
    # 避免用昨日数据覆盖今日正确情绪记录。调度已改 20:15，此处为兜底。
    td = result.get("trade_date")
    if td and td < _dt.date.today().isoformat():
        logger.info("情绪落库跳过：最新 K 线 %s < 今日（当日数据未就绪，宁缺毋滥）", td)
        return
    save_emotion(result)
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
        ("涨停池/同花顺热点", lambda: update_zt_pools()),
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


def _run_backup() -> None:
    from app.services.backup_service import backup_now

    backup_now()


def job_minute_archive() -> None:
    """每日 15:40：分钟线采集（全市场前 200 只），并清理过期分钟线。"""
    if not is_trade_day():
        return
    _safe("分钟线归档", lambda: update_minute_kline(freq="5", limit=200))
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


def job_evolution_check() -> None:
    """每日 09:20（早盘宝前）：核验早盘宝 morning 进化状态，推送到微信提醒。

    # 背景（2026-08-26）：早盘宝曾被 master 判淘汰(evolution_skill 里 morning 淘汰 w=0.3)
    # 导致整组剔除无推送。剔除早期污染后，需持续核验 morning 是否回到正常状态。
    # 本次核验：读 evolution_skill 里当前环境的 morning 状态/权重——
    #   - 若仍"淘汰"/权重<0.5：推送告警，提示早盘宝可能被误淘汰（需人工介入）
    #   - 否则推送正常确认（早盘宝进化健康）
    # 幂等：push_message 内部按"同日同标题 6h"去重。
    """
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
            # 精确环境查不到则回退"全部"
            if row is None:
                row = db.execute(
                    select(EvolutionSkill)
                    .where(
                        EvolutionSkill.strategy_type == "morning",
                        EvolutionSkill.skill_key == "all",
                    )
                ).scalar_one_or_none()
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
                f"morning 在 {env} 环境状态为「{status}」(权重 {weight})，低于 0.5 会被整组剔除，"
                f"早盘宝今日可能无推送！\n样本 {sample}，3日胜率 {wr}%。\n请核对 evolution_skill 与"
                " strategy_evolution 数据是否被早期批次污染（见 knowledge/troubleshooting/2026-08-26-morning-empty.md）。",
            )
        else:
            _notify_agent(
                "早盘宝进化核验",
                f"morning 在 {env} 环境状态「{status}」(权重 {weight})，样本 {sample}，"
                f"3日胜率 {wr}%。早盘宝进化健康，今日正常推送。",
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
        "detail": "Phase 0-3/5 已上线。Phase 4 按板块回放：自动激活阈值 = 某(板块×策略)回填样本≥30，每轮进化后自检（9-09 实测最大板块组 18/30：电子信息、化学原料各 18；≥30 组数 0）。老大 9-09 拍板 A：due_date 顺延为检查点 9-22，期间停每日逾期提醒，破门槛由自动激活机制负责；9-22 仍未破则恢复提醒。见 briefs/b18_two_level_evolution.md",
        "due_date": "2026-09-22",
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
        "detail": "回放 8-17 起全历史→回放样本库（分账）；Tushare 财务因子接线+基本面因子完整化；进化加显著性门槛。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-09-21",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E3",
        "title": "进化理想·阶段2 提速（三线逼近达标线+模拟盘启动）",
        "detail": "回放样本喂进化；三线仪表盘+进化引导 UI 上线；模拟盘启动（样本外回测达标=准入）。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-10-12",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E4",
        "title": "进化理想·阶段3 模拟验证（模拟盘 1-2 月+实盘导入通道）",
        "detail": "模拟盘验证每线达标→升小资金实盘；实盘导入通道开发（老大上传实盘数据）；组合资金层贯穿。见 decisions/2026-09-01-evolution-ideal-plan.md",
        "due_date": "2026-11-02",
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
        "detail": "Claude 任务14：webapp-testing 落地——主页/早盘宝/尾盘宝/选股器/进化理想 5 条关键路径 E2E 冒烟。见 decisions/2026-09-01-team-skills-audit.md",
        "due_date": "2026-09-21",
        "remind_time": "09:15",
        "status": "pending",
    },
    {
        "id": "E7",
        "title": "退潮日尾盘宝收紧（统一情绪强度计）",
        "detail": "9-03 复盘老大拍板：情绪强度计 0-100（五阶段+1进2晋级率+NH-NL+跌停家数合成）；尾盘宝三档收紧 40/25/15；早盘宝接入同一强度计。Claude 任务17。见 03-Knowledge/How-To/vibe情绪周期进阶指标.md",
        "due_date": "2026-09-14",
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
        if len(cells) < 4 or not re.fullmatch(r"[A-Z]\d+", cells[0]):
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


def _notify_agent(title: str, content: str) -> None:
    """agent 主动提醒用户：优先 dsh-weixin Bot，未配置则回退 push_message(PushPlus)。

    dsh-weixin Bot 是"我(agent)主动联系用户"的通道（ilink）；push_message 是项目常规推送
    （PushPlus 等）。提醒类消息两通道都发，确保用户能收到。
    """
    sent_via_bot = False
    try:
        from app.services.weixin_service import push_weixin

        sent_via_bot = push_weixin(content)
    except Exception as exc:  # noqa: BLE001
        logger.warning("微信Bot提醒失败: %s", exc)
    try:
        from app.services.push_service import push_message

        push_message(title, content)
    except Exception as exc:  # noqa: BLE001
        logger.warning("PushPlus提醒失败: %s", exc)
    logger.info("agent提醒已发送（微信Bot=%s, PushPlus=已尝试）: %s", sent_via_bot, title)


def job_concept_refresh() -> None:
    """每日收盘后：采集东财概念板块 + 成分股（update_concept_refresh）。

    数据源 = 东财 push2delay（免费弱风控；主域 push2 当前IP被断开）。概念板块成分股映射是
    两级进化架构"板块内单独进化"的板块粒度数据基础（补 StockBoard 覆盖不了的题材/概念板块）。
    幂等 upsert，可重复跑。
    """
    _safe("概念板块刷新", _run_concept_refresh)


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
