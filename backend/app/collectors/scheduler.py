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
from apscheduler.triggers.date import DateTrigger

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
        dedup_suffix=str(job_id), kind="alert",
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

    # 交易日 09:45：早盘宝自检 —— 当日锁定文件不存在即告警。
    # 2026-09-24 事故验收项：源被死代理全灭 ⇒ 09:26 任务"成功"但无锁定文件、全天零告警。
    scheduler.add_job(
        jobs.job_morning_health,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=45, timezone=TZ),
        id="morning_health",
        name="早盘宝自检",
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

    # 交易日 15:01 / 15:05：收盘（集合竞价）大单补采
    # 为什么单独一轮：刷新大单的只有上面这个「盘中桶」，其 cron 到 14:57 就停、函数内还有
    # `<= 15:00` 闸，而集合竞价成交 15:00:00 之后才出现 ⇒ 当日快照永远缺收盘那一段
    # （09-30 实测 max(trade_time)=14:56:08）。两次 tick 互为重试。
    # 与 16:35 `trap_data` **不重复拉取**：后者只采涨停池/解禁/质押，从不写 `big_deal`。
    scheduler.add_job(
        jobs.job_big_deal_close,
        CronTrigger(day_of_week="mon-fri", hour=15, minute="1,5", timezone=TZ),
        id="big_deal_close",
        name="收盘大单补采",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 盘中每 2 分钟：秒级实时预警（白名单实时价判止损，2026-09-22 立）
    # 与 intraday 的「预警扫描」（日K口径）并列；本 job 用实时价（腾讯 qt 秒级源）。
    scheduler.add_job(
        jobs.job_realtime_alert,
        CronTrigger(day_of_week="mon-fri", hour="9-14", minute="*/2", timezone=TZ),
        id="realtime_alert",
        name="秒级实时预警",
        replace_existing=True,
        misfire_grace_time=60,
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

    # 盘后 15:45：微龙战法自动选股（2026-10-28 老大令：原页面触发，加定时作交叉验证对照组）
    scheduler.add_job(
        jobs.job_microdragon_screen,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=45, timezone=TZ),
        id="microdragon_screen",
        name="微龙战法",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
    )

    # 盘后 15:50：A杀反抽自动选股（2026-10-28 老大令：原页面触发，加定时作交叉验证对照组）
    scheduler.add_job(
        jobs.job_rebound_screen,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=50, timezone=TZ),
        id="rebound_screen",
        name="A杀反抽",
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

    # 交易日 15:45：选股结果预计算（二刀「秒开」）——排在 15:40 分钟线归档之后，
    # 此时当日 K 线/指标已定，8 个内置策略各跑一次并落缓存 ⇒ 当天再点秒回。
    scheduler.add_job(
        jobs.job_screener_precompute,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=45, timezone=TZ),
        id="screener_precompute",
        name="选股缓存预计算",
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

    # 2026-12-22：16:20 那次常拿到上一交易日数据（12-21 16:20 入库的龙虎榜仍是 12-18 的 83/48/263）
    # ⇒ 追加 18:40 当日兜底复采（upsert 幂等；已有当日数据则等同刷新）
    scheduler.add_job(
        jobs.job_market_struct,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=40, timezone=TZ),
        id="market_struct_catchup",
        name="市场结构采集(18:40兜底)",
        replace_existing=True,
        misfire_grace_time=1800,
        coalesce=True,
        max_instances=1,
    )

    # 2026-12-22：股指期货 15:35 那次源常未更新（当日 0 条）⇒ 18:45 兜底重采
    scheduler.add_job(
        jobs.job_futures_catchup,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=45, timezone=TZ),
        id="futures_catchup",
        name="股指期货兜底",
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

    # 交易日 21:30 / 22:00：concept_board **写入窗口兜底补跑**（最多 2 次，幂等）。
    # 立据（2026-09-29）：`concept_board` 唯一写盘路径 = `update_concept_boards()`
    #   ← `run_concept_refresh()` ← `job_daily_check`（21:00）——**没有第二个窗口**
    #   （`job_concept_refresh` 未注册进 scheduler），21:00 那一次失败 ⇒ 当天整天 0 行
    #   （09-21 有先例）。判据见 `concept_service.run_board_catchup`：当日行数
    #   `< COVERAGE_ABS_FLOOR_BOARD`（现 300）才跑；达标即跳过（阴性对照）。
    # 幂等：写盘是 (concept_code, trade_date) 上的 upsert ⇒ 同日重复写不产生重复行。
    scheduler.add_job(
        jobs.job_concept_board_catchup_2130,
        CronTrigger(hour=21, minute=30, timezone=TZ),
        id="concept_board_catchup_2130",
        name="概念板块写入窗口补跑(21:30)",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )
    scheduler.add_job(
        jobs.job_concept_board_catchup_2200,
        CronTrigger(hour=22, minute=0, timezone=TZ),
        id="concept_board_catchup_2200",
        name="概念板块写入窗口补跑(22:00)",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 16:35：P2 排雷数据采集（涨停池/同花顺热点/解禁/质押）
    # ⚠️ 2026-09-22 修：涨停四池改**显式传当日**（交易日历口径）。
    # 病因：原缺省日期取自 K 线最新日，而当日 K 线 20:00 才落库 ⇒ 16:35 永远采到**前一交易日**
    # ⇒ 当日池永远缺（09-21 官方池实测整日缺失，屏上「连板梯队」退回显示 09-18）。
    # 日志实锤：09-17 写 89(=09-16 家数) / 09-18 写 47(=09-17) / 09-21 写 78(=09-18)。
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

    # 交易日 20:10：涨停四池**当日**兜底补采（幂等）—— 16:35 那次若撞上源未定稿/网络抖动，
    # 当日池就缺一天，而它是情绪(官方炸板率/晋级率微调)/连板梯队/分层晋级率的口径来源。
    scheduler.add_job(
        jobs.job_zt_pool_backfill,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=10, timezone=TZ),
        id="zt_pool_backfill",
        name="涨停池当日兜底补采",
        replace_existing=True,
        misfire_grace_time=1800,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:20：回填回放样本的 1/3/5 日标签（E3 标签段，2026-09-26 接链）
    # 时点理由：K 线 20:00 落库之后（`AGENTS.md v1.8.72①`「任务时点必须晚于其数据源就绪刻」），
    #   晚于 20:10 的涨停池兜底（避开同库写锁），且早于 20:35 的进化 —— 回放样本将来接进
    #   进化时，标签须先就位。首跑 12 万行积压实测 77.5s；日常回填「前一日及更早写入、
    #   窗口已满」的样本 —— 样本由 E2 影子库日增量 21:40 写入（本 job 跑在其**之前**，
    #   这是刻意的，理由见 `jobs.job_replay_label_backfill` docstring）。
    scheduler.add_job(
        jobs.job_replay_label_backfill,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=20, timezone=TZ),
        id="replay_label_backfill",
        name="回放标签回填",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:40：决策日志已实现收益回填（派单 `20260928-1450` · MVP 第 2 件）
    # 时点理由：晚于 20:00 日 K 落库（`AGENTS.md v1.8.72①`），避开 20:20 标签回填 /
    #   20:35 进化的同库写锁，早于 20:45 复盘推送 ⇒ 当晚复盘即读得到当天回填。
    # 纯本地（不耗 AI 额度）；基准指数在线取，失败不抛、只留痕。
    scheduler.add_job(
        jobs.job_decision_backfill,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=40, timezone=TZ),
        id="decision_backfill",
        name="决策日志回填",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:50：模拟盘曲线日更 —— 2026-10-15 停用（旧短线模拟盘方向已被证伪，
    #   产物 paper_trade_curve.jsonl 无读方；已被新引擎影子 enhanced_index 20:40/45/50 取代）
        #
    # scheduler.add_job(
    #     job_paper_trade_curve,
    #     CronTrigger(day_of_week="mon-fri", hour=20, minute=50, timezone=TZ),
    #     id="paper_trade_curve",
    #     name="模拟盘曲线日更",
    #     replace_existing=True,
    #     misfire_grace_time=3600,
    #     coalesce=True,
    #     max_instances=1,
    # )

    # 每周五 21:50：回放 → 评估通道（E3 重定第 2 条，2026-09-26 接链）—— **只做评估读数**，
    # 不碰进化权重面、不让进化读回放表（DSH 2026-09-26 裁定：回放样本用于校准「秤」而非喂权重）。
    # 时点理由：晚于 20:00 日K、20:20 标签回填、21:40 E2 影子库日增量（本周最后一批样本）
    #   ⇒ 本周样本与标签齐；详见 `jobs.job_replay_eval` docstring。
    scheduler.add_job(
        jobs.job_replay_eval,
        CronTrigger(day_of_week="fri", hour=21, minute=50, timezone=TZ),
        id="replay_eval",
        name="回放评估读数",
        replace_existing=True,
        misfire_grace_time=3600,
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

    # 交易日 20:45：收盘后推送每日复盘（甲案 2026-09-17 重排：20:00 就绪 → 20:05 指标
    # → 20:35 进化 → 20:45 复盘）。重排理由：原 20:10 的复盘**拿不到当日进化数据**，
    # 因进化排 20:05 却抢跑在其数据源（指标 20:30）之前 ⇒ 「复盘带最新进化」从未成立。
    scheduler.add_job(
        jobs.job_daily_review,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=45, timezone=TZ),
        id="daily_review",
        name="每日复盘推送",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # 交易日 20:35：策略自我进化（甲案 2026-09-17 重排：20:00 数据就绪 → 20:05 指标 →
    # 20:35 记录当日所有选股板块 → 回填表现 → 提炼技能 → 中枢进化下发权重 → 20:45 复盘用最新进化数据）
    # 重排病灶：进化原排 20:05、其数据源 `indicator_refresh` 排 20:30 ⇒ 进化跑在数据源之前，
    # 选股侧被 `assert_indicator_ready` 整段拦下（09-15 永久缺 90 条 / 09-08 全失）。
    # 慢日安全网 = evolution_service._wait_indicator_ready（指标实测最慢 30m17s）。
    scheduler.add_job(
        jobs.job_strategy_evolution,
        CronTrigger(day_of_week="mon-fri", hour=20, minute=35, timezone=TZ),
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

    # 每日 20:05：全市场技术指标预计算（选股器技术因子的数据源，防止指标停更）
    # 甲案 2026-09-17 提前：原 20:30 **无任何依赖依据**（git log -S 仅见基线提交 72a5c6b；
    # compute_and_store 只读 kline_daily，而 kline 15:35 posttrade 即写定、20:00 只是复检，
    # 实测 daily_data_ready 仅耗时 1.6~2.5 s）⇒ 提前到 20:05，让进化（20:35）拿到当日指标。
    # 实测耗时 10m00s~30m17s（09-16/09-15/09-14）⇒ 慢日由进化侧等待逻辑兜底。
    scheduler.add_job(
        jobs.job_indicator_refresh,
        CronTrigger(hour=20, minute=5, timezone=TZ),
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
    #
    # 🔴 2026-09-21 老大拍板「治」（DSH 执行）：宽限从 3600（1 小时）放宽到 86400（24 小时）。
    # 病根：本机夜间会休眠，03:30 触发时机器在睡；醒来若已超宽限，APScheduler **直接丢弃**该次
    #   （coalesce 只保证"不重复补跑"，不保证"会补跑"）⇒ 09-18/19/20/21 连续 4 晚备份静默消失，
    #   而"备份过期"这件事没有任何告警（失败看不见 = 最坏的一类）。
    # 处置：①宽限放宽到 24 小时（当天醒来就补跑）②配合下面的启动补跑判据（服务整天没起来的兜底）。
    #   ⚠️ 改宽限只对"服务活着"有效；服务本身没起来的情况靠 `_maybe_schedule_backup_catchup`。
    scheduler.add_job(
        jobs.job_backup,
        CronTrigger(hour=3, minute=30, timezone=TZ),
        id="backup",
        name="数据库备份",
        replace_existing=True,
        misfire_grace_time=86400,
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


# ── 备份补跑判据（2026-09-21 立，背景见上面 backup job 的注释）──────────────────
BACKUP_CATCHUP_NOT_BEFORE_HOUR = 4  # 03:30 的备份，04:00 之后（半小时缓冲）才判"今天缺了"


def _backup_catchup_needed(now: dt.datetime, latest: dt.datetime | None) -> bool:
    """纯判据：是否需要为"今天"补跑一次数据库备份。

    - 04:00 之前不判（03:30 那次的正常调度窗口还没过完，不许抢跑）；
    - 一份备份都没有 ⇒ 要补；
    - 最新备份的日期早于今天 ⇒ 今天的还没落盘，要补；
    - 最新备份就是今天的 ⇒ 不补（正常夜、或已补过，都不会重复跑）。

    为什么门槛取 04:00 而不是更晚：进程若在 03:30 之前就挂了（或没起来），
    内存 jobstore 下 APScheduler 不会替当天的 03:30 补跑，下一次要等到明天 03:30 ——
    所以过了 03:30 越早判定越好，只要留半小时缓冲避开正常调度窗口即可。
    """
    if now.hour < BACKUP_CATCHUP_NOT_BEFORE_HOUR:
        return False
    if latest is None:
        return True
    return latest.date() < now.date()


def _maybe_schedule_backup_catchup(scheduler: BackgroundScheduler) -> None:
    """启动时兜底：今天的备份缺失 ⇒ 60 秒后补跑一次（date 触发，跑完自销）。

    为什么放在"启动"而不是更频繁地查：备份是 2.5 GB 级动作，判据只需覆盖
    「服务没在 03:30 起来」与「起来了但机器睡着、醒来又超了宽限」两种情形；
    另外把判据结论写进日志（需要补跑=是/否），这样"备份到底补没补"有据可查 —— 
    09-18~09-21 那 4 晚就是死在没有判据、也没有告警上。
    """
    from app.services.backup_service import latest_backup_time

    now = dt.datetime.now()
    latest = latest_backup_time()
    latest_text = latest.strftime("%Y-%m-%d %H:%M:%S") if latest else "无"
    needed = _backup_catchup_needed(now, latest)
    logger.info("备份补跑判据：最新备份=%s，需要补跑=%s", latest_text, needed)
    if not needed:
        return
    scheduler.add_job(
        jobs.job_backup,
        DateTrigger(run_date=now + dt.timedelta(seconds=60)),
        id="backup_catchup",
        name="数据库备份（启动补跑）",
        replace_existing=True,
        misfire_grace_time=None,  # date 触发：迟到也要跑，别被宽限吃掉
        max_instances=1,
    )
    logger.warning("今天的数据库备份缺失（最新=%s）⇒ 已排定 60 秒后补跑一次", latest_text)
    jobs._notify_agent(
        "⚠ 数据库备份补跑",
        f"服务启动时发现今天的数据库备份缺失（最新备份：{latest_text}）⇒ 60 秒后自动补跑一次。"
        "若连续多日出现，说明夜间 03:30 被睡眠/停机吃掉，查开机时间与 misfire_grace_time。",
    )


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
    _maybe_schedule_backup_catchup(_scheduler)


def stop_scheduler() -> None:
    """停止调度器（幂等）。"""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("调度器已停止")
    _scheduler = None
