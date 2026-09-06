"""APScheduler 定时调度器。

策略：
- 盘中/盘后任务自动跳过非交易日（jobs 内判断）
- 调度器由 FastAPI lifespan 启停（见 app/main.py）
- 环境变量 SCHEDULER_ENABLED=false 可禁用（测试/开发时避免误触发网络请求）
"""
import datetime as dt

from apscheduler.events import EVENT_JOB_ERROR
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.collectors import jobs
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("scheduler", "sys")

TZ = "Asia/Shanghai"


# 调度任务异常告警去重标记（ponytail: 用进程内变量不用文件——同 tail_service 幂等守卫，
# 目的只是"当天让人知道某 job 挂了"，进程重启后重推一次无害且更简单；若未来要多进程/
# 跨重启去重，再换 DATA_DIR 标记文件或 DB 字段）
_job_error_alerted: dict[str, str] = {}  # job_id -> 已告警日期（isoformat）


def _on_job_error(event) -> None:
    """EVENT_JOB_ERROR 监听：job 异常时 logger 落盘 + 多渠道告警（一天一告警幂等）。

    背景：16:50 静默停摆事故就是缺 listener——job 抛异常只写日志无人知晓。
    元数据记全 job_id / scheduled_run_time / exception，便于追溯。
    """
    job_id = getattr(event, "job_id", None) or "unknown"
    today = dt.date.today().isoformat()
    if _job_error_alerted.get(job_id) == today:
        return
    _job_error_alerted[job_id] = today

    run_time = getattr(event, "scheduled_run_time", None)
    exc = getattr(event, "exception", None)
    logger.error(
        "调度任务异常 job_id=%s scheduled_run_time=%s exception=%r",
        job_id, run_time, exc,
    )
    jobs._notify_agent(
        "⚠ 调度任务异常",
        f"今天({today}) 定时任务 {job_id} 执行异常（计划运行时间 {run_time}）：{exc!r}。"
        "详情见日志，请排查。",
    )


def build_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=TZ)

    # 盘前 08:30：隔夜数据增量
    scheduler.add_job(
        jobs.job_pretrade,
        CronTrigger(day_of_week="mon-fri", hour=8, minute=30, timezone=TZ),
        id="pretrade",
        name="盘前增量",
        replace_existing=True,
        misfire_grace_time=300,
        coalesce=True,
        max_instances=1,
    )

    # 工作日 09:26：早盘宝竞价选股（9:25 开盘价确定后）
    scheduler.add_job(
        jobs.job_morning_screen,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=26, timezone=TZ),
        id="morning_screen",
        name="早盘宝",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 09:15：延时工作到期提醒（读 knowledge/schedule.md 到期项，推送到微信）
    scheduler.add_job(
        jobs.job_due_reminder,
        CronTrigger(hour=9, minute=15, timezone=TZ),
        id="due_reminder",
        name="到期提醒",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 工作日 09:20：早盘宝进化状态核验 + 微信提醒（早盘宝前，判 morning 是否被误淘汰）
    scheduler.add_job(
        jobs.job_evolution_check,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=20, timezone=TZ),
        id="evolution_check",
        name="进化核验提醒",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:15 收盘数据就绪后：早盘宝当日选股表现统计
    # （原 15:00 在 15:35 日K入库前执行，当日 day_close/day_pct 永远为空，改到 20:00 数据就绪后）
    scheduler.add_job(
        jobs.job_morning_stat,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=15, timezone=TZ),
        id="morning_stat",
        name="早盘宝当日统计",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 盘中 09:30-15:00 每 3 分钟（工作日）
    scheduler.add_job(
        jobs.job_intraday,
        CronTrigger(day_of_week="mon-fri", hour="9-14", minute="*/3", timezone=TZ),
        id="intraday",
        name="盘中分钟线",
        replace_existing=True,
        misfire_grace_time=120,
        coalesce=True,
        max_instances=1,
    )

    # 工作日 14:30：盘尾宝预生成（收盘前布局）
    scheduler.add_job(
        jobs.job_tail_screen,
        CronTrigger(day_of_week="mon-fri", hour=14, minute=30, timezone=TZ),
        id="tail_screen",
        name="盘尾宝",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 盘后 15:35：全市场日K增量
    scheduler.add_job(
        jobs.job_posttrade,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=35, timezone=TZ),
        id="posttrade",
        name="盘后增量日K",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 15:40：分钟线归档 + 清理
    scheduler.add_job(
        jobs.job_minute_archive,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=40, timezone=TZ),
        id="minute_archive",
        name="分钟线归档",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 15:50：风控权益快照 + 回撤/单日亏损预警（P0）
    scheduler.add_job(
        jobs.job_risk_snapshot,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=50, timezone=TZ),
        id="risk_snapshot",
        name="风控权益快照",
        replace_existing=True,
        misfire_grace_time=900,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:15：情绪指标落库（赚钱效应趋势积累）
    # （原 15:45 在 15:35 日K入库前执行会取到昨日数据覆盖昨日情绪记录，改到 20:00 数据就绪后）
    scheduler.add_job(
        jobs.job_emotion_daily,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=15, timezone=TZ),
        id="emotion_daily",
        name="情绪落库",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 16:20：市场结构采集（龙虎榜/北向/概念热度，P1；概念逐接口约2-4分钟）
    scheduler.add_job(
        jobs.job_market_struct,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=20, timezone=TZ),
        id="market_struct",
        name="市场结构采集",
        replace_existing=True,
        misfire_grace_time=1800,
        coalesce=True,
        max_instances=1,
    )

    # 每日（收盘后 15:30-22:00）每 30 分钟：概念板块成分股增量补全一批
    # 温和速率（每批20板块×0.8s间隙≈30秒）+ 已采板块跳过（增量），
    # 直至覆盖全部概念板块（504个），不重复请求——防封，且 8-28 前自然补全。
    scheduler.add_job(
        jobs.job_concept_backfill,
        CronTrigger(hour="15-22", minute="*/30", timezone=TZ),
        id="concept_backfill",
        name="概念板块增量补全",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 16:35：P2 排雷数据采集（涨停池/同花顺热点/解禁/质押）
    scheduler.add_job(
        jobs.job_trap_data,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=35, timezone=TZ),
        id="trap_data",
        name="排雷数据采集",
        replace_existing=True,
        misfire_grace_time=1800,
        coalesce=True,
        max_instances=1,
    )

    # 每 30 分钟：财经快讯实时刷新（板块标注 + 无用过滤，全天运行）
    scheduler.add_job(
        jobs.job_news_flash,
        CronTrigger(minute="*/30", timezone=TZ),
        id="news_flash",
        name="快讯实时刷新",
        replace_existing=True,
        misfire_grace_time=300,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:10：收盘后推送每日复盘（20:00 今日数据就绪后执行，保证数据详细准确）
    scheduler.add_job(
        jobs.job_daily_review,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=10, timezone=TZ),
        id="daily_review",
        name="每日复盘推送",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:05：策略自我进化（每日复盘数据产生后：20:00 数据就绪保障 K 线补全
    # → 记录当日所有选股板块 → 回填表现 → 提炼技能 → 中枢进化下发权重 → 20:10 复盘推送用最新进化数据）
    scheduler.add_job(
        jobs.job_strategy_evolution,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=5, timezone=TZ),
        id="strategy_evolution",
        name="策略自我进化",
        replace_existing=True,
        misfire_grace_time=1800,
        coalesce=True,
        max_instances=1,
    )

    # 每日 21:00：数据自检与补缺（含股票列表刷新）
    scheduler.add_job(
        jobs.job_daily_check,
        CronTrigger(hour=21, minute=0, timezone=TZ),
        id="daily_check",
        name="数据自检补缺",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 21:05：股票列表刷新（增量拉取上市新股，防止新股如宇树 688836 查不到）
    scheduler.add_job(
        jobs.job_stock_list_refresh,
        CronTrigger(hour=21, minute=5, timezone=TZ),
        id="stock_list_refresh",
        name="股票列表刷新",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 20:00：保障今日数据就绪（全市场日K未更新则补跑 + 回填刷新页面数据）
    scheduler.add_job(
        jobs.job_daily_data_ready,
        CronTrigger(hour=20, minute=0, timezone=TZ),
        id="daily_data_ready",
        name="今日数据就绪",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 19:30：增强数据时效维护（新闻/财务/估值轮转刷新）
    scheduler.add_job(
        jobs.job_enhance_refresh,
        CronTrigger(hour=19, minute=30, timezone=TZ),
        id="enhance_refresh",
        name="增强数据时效刷新",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 20:30：全市场技术指标预计算（选股器技术因子的数据源，防止指标停更）
    scheduler.add_job(
        jobs.job_indicator_refresh,
        CronTrigger(hour=20, minute=30, timezone=TZ),
        id="indicator_refresh",
        name="指标预计算",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 03:00：缓存清理（__pycache__ 每次运行都产生，每日清）
    scheduler.add_job(
        jobs.job_cleanup_caches,
        CronTrigger(hour=3, minute=0, timezone=TZ),
        id="cleanup_caches",
        name="缓存清理",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 每日 03:30：数据库在线备份（保留最近 7 份）
    scheduler.add_job(
        jobs.job_backup,
        CronTrigger(hour=3, minute=30, timezone=TZ),
        id="backup",
        name="数据库备份",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 每 5 分钟：心跳自检（记录服务存活 + 端口健康，便于排查"打不开页面"）
    scheduler.add_job(
        jobs.job_heartbeat,
        CronTrigger(minute="*/5", timezone=TZ),
        id="heartbeat",
        name="心跳自检",
        replace_existing=True,
        misfire_grace_time=120,
        coalesce=True,
        max_instances=1,
    )

    return scheduler


_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    """启动调度器（幂等）。"""
    global _scheduler
    if not settings.scheduler_enabled:
        logger.info("调度器已禁用（SCHEDULER_ENABLED=false）")
        return
    if _scheduler and _scheduler.running:
        return
    _scheduler = build_scheduler()
    _scheduler.add_listener(_on_job_error, EVENT_JOB_ERROR)
    _scheduler.start()
    jobs_list = [f"{j.id}@{j.trigger}" for j in _scheduler.get_jobs()]
    logger.info("调度器已启动: %s", jobs_list)


def stop_scheduler() -> None:
    """停止调度器（幂等）。"""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("调度器已停止")
    _scheduler = None
