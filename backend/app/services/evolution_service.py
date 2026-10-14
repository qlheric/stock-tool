"""策略自我进化服务：每日选股快照 → 回填实际表现 → 提炼技能 → 驱动选股。

闭环（随每日数据不断自我进化）：
1. record_daily_strategies()：每日复盘后（16:00）记录当日各策略选股
   （早盘宝/尾盘宝锁定结果、选股器策略、建仓候选）+ 环境快照（牛熊震荡/情绪/闸门）
2. backfill_evolution()：对已过期的记录回填 1/3/5 日实际表现（K 线）
3. refine_skills()：按"环境 × 策略"分组统计胜率/达标率 → 提炼/更新进化技能
   - 强化：样本≥10 且 3日胜率≥55% 且 达标率≥40%  ← 55/40 **真源 = trading_style.EVOLUTION_TARGETS**
   - 稳定：样本≥10 且 3日胜率≥45%                 ← 45 同上（near_win_rate）
   - 观察：样本不足
   - 淘汰：样本≥10 且 3日胜率<40%                 ← 此处 40 是**胜率**淘汰线，与上面 EVOLUTION_TARGETS
                                                    的 hit_rate（3日**达标率**）**不同义**，勿混用
4. skill_weights()：把技能状态映射为选股加成（供建仓候选加权，可选接入）
"""
import datetime as dt
import json
import time

from sqlalchemy import and_, exists, func, or_, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.evolution import EvolutionSkill, StrategyEvolution
from app.models.kline import KlineDaily
from app.models.selection_run import SelectionRun
from app.services.forward_return import forward_return_pct

logger = get_logger("evolution", "calc")

# 达标标准：3 日涨幅 ≥3% 视为"达标"（波段收益底线）
HIT_3D_THRESHOLD = 3.0
# 提炼门槛：样本数
MIN_SAMPLES = 10
# 淘汰判定最小样本：单日样本（如某策略当日全亏）不足以判定"策略差"，需 ≥2 天样本
ELIMINATE_MIN_SAMPLES = 20
# 淘汰判定胜率线（%）：**这是"胜率"线**，与 `trading_style.EVOLUTION_TARGETS["hit_rate"]`（3日**达标率**线）
# 数值同为 40 但**不同义** —— 严禁把后者搬到这里（口径分叉台账 D3 的 40 陷阱）。
ELIMINATE_WIN_RATE = 40.0


def _skill_status_weight(win_rate_3d: float, hit_rate: float, n: int,
                         win_benchmark: float | None = None) -> tuple[str, float]:
    """进化技能判档：按 3 日胜率 / 3 日达标率 / 样本数 给 (状态, 权重)。

    阈值**真源 = `trading_style.EVOLUTION_TARGETS`**（整体口径）—— 与仪表盘
    `master_strategy_service._goal_progress` 的达标进度条**同源**；本函数不再硬编码
    55/40/45，否则「进度条描述的线」与「权重判定执行的线」会各自漂移（2026-10-02 D3）。
    函数内取模块属性 ⇒ 测试可打桩、口径只有一处定义。

    **必胜严格度 B（2026-10-14 老大拍板）**：传入 `win_benchmark`（市场基准正收益率）时
    改用 `lift = win_rate_3d - win_benchmark` 判档（lift>0=强化、>-5=观察、否则淘汰），
    弃用旧的 55/40 绝对门（46h 证伪链：市场基准 3 日胜率 42%，55% 不可达）与「达标率
    pct>=3%」（小赚也是赚：pct>0 即赚）。未传 `win_benchmark` 时回退旧逻辑（向后兼容）。

    调用方职责：`refine_skills._write_skill` 负责"独立战法/独立功能层"的分支与后续的
    E(R) 负期望强制降档；本函数只管纯判档。
    """
    from app.services import trading_style as _ts

    cfg = _ts.EVOLUTION_TARGETS
    if n < MIN_SAMPLES:
        return "观察", 0.8
    if win_benchmark is not None:
        # 必胜 B：跑赢基准=强化；略跑输（5pp 内）=观察；明显跑输=淘汰
        lift = win_rate_3d - win_benchmark
        if lift > 0:
            return "强化", 1.3
        if lift > -5:
            return "观察", 0.8
        return "淘汰", 0.3
    # 回退旧逻辑（向后兼容，待 refine_skills 接入 market_win）
    if win_rate_3d >= cfg["win_rate"] and hit_rate >= cfg["hit_rate"]:
        return "强化", 1.3
    if win_rate_3d >= cfg["near_win_rate"]:
        return "稳定", 1.0
    if win_rate_3d < ELIMINATE_WIN_RATE and n >= ELIMINATE_MIN_SAMPLES:
        return "淘汰", 0.3
    return "观察", 0.8


# ===== 估值口径污染隔离闸（DSH 2026-09-16 16:50 派单① 裁定 · 甲案：冻结）=====
# 背景：`screener_value_pick`（估值选股）在干净起点之前产生的样本受口径污染。
#       裁定原话：「样本不干净就不该进统计，加成侧拦截只是遮住症状」⇒ **落刀在提炼侧**，
#       污染期内样本「只读不参与」——既不进 sample_count、也不下发 weight。
# 冻结期语义：该策略走**无进化加成的裸策略**（weight 中性 1.0）；既有技能行**保留、不置 0、不删行**
#       （可审计），只是不再被刷新 ⇒ 自然「标记不生效」。
# 解冻门（初值，改阈值需 DSH 复核）：干净 sample_count >= 30 **且** 干净交易日 >= 10。
#
# ⚠️ 真源单点（v1.8.4② 真源戒律）：本处是唯一权威定义。消费者
#    （`refine_skills` 提炼面 / `master_strategy_service.run_evolution_round` 下发面）
#    一律 `import` 本函数，**禁止各抄一份**——两份副本必然分叉。
CONTAMINATION_CLEAN_START = "2026-09-16"  # 干净起点 = 该交易日收盘后
CONTAMINATION_MIN_CLEAN_SAMPLES = 30
CONTAMINATION_MIN_CLEAN_DAYS = 10
CONTAMINATION_FROZEN_STRATEGIES = frozenset({"screener_value_pick"})


def contamination_gate(strategy_type: str, items: list) -> tuple[list, dict]:
    """估值口径污染隔离闸：返回 (可用样本, 诊断字典)。

    - 非冻结策略            ⇒ 原样返回 items（零开销、零行为变化）
    - 冻结策略·未达解冻门   ⇒ 返回**空列表**（连干净样本也暂不参与，等攒够 30/10 再放行）
    - 冻结策略·已达解冻门   ⇒ 只返回干净样本（污染样本永久剔除）

    返回空列表时，调用方各自的「样本不足 ⇒ 不更新 / 不下发」既有路径自然生效，
    无需在调用方写冻结特判分支。

    诊断字段：frozen / clean_n / clean_days / dirty_n / reason
    """
    if strategy_type not in CONTAMINATION_FROZEN_STRATEGIES:
        return items, {"frozen": False, "clean_n": len(items), "clean_days": 0,
                       "dirty_n": 0, "reason": "非冻结策略"}
    clean = [x for x in items
             if (getattr(x, "trade_date", "") or "") >= CONTAMINATION_CLEAN_START]
    clean_days = len({(getattr(x, "trade_date", "") or "") for x in clean})
    thawed = (len(clean) >= CONTAMINATION_MIN_CLEAN_SAMPLES
              and clean_days >= CONTAMINATION_MIN_CLEAN_DAYS)
    diag = {
        "frozen": not thawed,
        "clean_n": len(clean),
        "clean_days": clean_days,
        "dirty_n": len(items) - len(clean),
        "reason": "已解冻" if thawed else (
            f"冻结中（干净样本 {len(clean)}/{CONTAMINATION_MIN_CLEAN_SAMPLES}，"
            f"干净交易日 {clean_days}/{CONTAMINATION_MIN_CLEAN_DAYS}）"),
    }
    return (clean if thawed else []), diag


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _snapshot_environment(db) -> dict:
    """当日环境快照（市场环境/情绪/赚钱效应闸门）。"""
    env = {"environment": "震荡", "emotion_phase": "", "gate": ""}
    try:
        from app.services.market_environment_service import get_market_environment

        env_data = get_market_environment()
        env["environment"] = env_data.get("env", "震荡")
    except Exception as exc:  # noqa: BLE001
        logger.warning("环境快照取数失败（market environment）：%s", exc)
    try:
        from app.models.emotion import EmotionDaily

        emo = db.execute(select(EmotionDaily).order_by(EmotionDaily.trade_date.desc()).limit(1)).scalar_one_or_none()
        if emo is not None:
            env["emotion_phase"] = getattr(emo, "emotion_phase", "") or ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("环境快照取数失败（emotion_phase）：%s", exc)
    try:
        from app.services.money_effect_gate import get_market_gate

        g = get_market_gate()
        if not g.get("is_pending"):
            env["gate"] = g.get("gate", "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("环境快照取数失败（money_effect_gate）：%s", exc)
    return env


# 🔴 P0（2026-09-17 DSH 派单 `20260917-1109` · 第 1 步）：选股侧记录前「等指标就绪」。
# 病灶（DSH 11:0x 实测 + 日志实证）：进化 20:05 跑在它的数据源 20:30（指标预计算）之前
# ⇒ 8 条核心策略 + 行业精选全被前置闸拦下（09-15 永久缺 90 条、09-08 全失）。
# 甲案（DSH 11:15 放行）把指标挪到 20:05、进化挪到 20:35；本条是**安全网** ——
# 指标实测最慢 30m17s（09-14），慢日/断网日仍可能晚于 20:35 ⇒ 必须等，不能抢跑。
# 判据复用 `screener_service.assert_indicator_ready`（同一个闸，不另造一套）。
_WAIT_INTERVAL_S = 30
_WAIT_TIMEOUT_S = 40 * 60


def _wait_indicator_ready(
    timeout_s: int = _WAIT_TIMEOUT_S, interval_s: int = _WAIT_INTERVAL_S
) -> bool:
    """等指标就绪：就绪返回 True；超时返回 False（**不抛**，交回前置闸走既有失败路径）。

    每次探测**新建短会话、用完即关**，不复用调用方那个长事务会话 —— WAL/SQLite 下长会话
    可能持等待开始前的旧快照，那样永远看不到指标推进、白等满上限。
    幂等：已就绪时第一次探测即返回，不 sleep、不改变写入结果。
    """
    from app.services.screener_service import IndicatorNotReady, assert_indicator_ready

    # 下限 1 s：防调用方传 0/负数时空转（实测 interval_s=0 会在 1 s 内打 38,295 次探测、
    # 把日志写爆 9.1 MB；每次探测 = 2 次全表 MAX 扫，`indicator_daily` 无 trade_date 索引
    # ⇒ 单次约 153 ms。生产默认 30 s，本下限只防误用）。
    interval_s = max(1, interval_s)
    start = dt.datetime.now()
    deadline = start + dt.timedelta(seconds=timeout_s)
    n = 0
    while True:
        n += 1
        db = SessionLocal()
        try:
            assert_indicator_ready(db)
            if n > 1:
                logger.info("进化-选股侧等待指标就绪：已就绪，第 %d 次探测放行", n)
            return True
        except IndicatorNotReady as exc:
            waited = int((dt.datetime.now() - start).total_seconds())
            if dt.datetime.now() >= deadline:
                logger.error(
                    "进化-选股侧等待指标就绪超时（探测 %d 次 / %d s 内上游未就绪）-> "
                    "放弃等待，交回前置闸按既有失败路径逐条报错（不静默写 0 条）",
                    n,
                    timeout_s,
                )
                return False
            # 可 grep 的等待行（DSH 派单要求）：每次探测都打，排障时能看窗口推进
            logger.warning(
                "进化-选股侧等待指标就绪：%s（第 %d 次探测，已等 %ds / 上限 %ds）",
                exc,
                n,
                waited,
                timeout_s,
            )
        finally:
            db.close()
        time.sleep(interval_s)


# ===== 选股层「跑全」判据（2026-09-25 · DSH 派单 `20260925-1921`）=====
# 13 = 8 条核心选股策略（`CORE_EVOLUTION_STRATEGIES`）＋ 5 条行业精选（`list_industries()[:5]`）。
# 复用于两处，**同一个字面量只能有一份**（两份副本必然分叉）：
#   ① 下面 3.55「全 0 告警」的前置（原就地写的 `_ALL_ZERO_MIN = 13`）；
#   ② 「选股层完成记录」的写入门（`_record_selection_completion`）。
_SELECTION_STRATEGY_MIN = 13


def _record_selection_completion(
    db, today: str, *, qualified_count: int, attempted: int, indicators_ready: bool
) -> bool:
    """写当日「选股层完成记录」（**唯一生产者** · 与选股行同一次 commit 落库）。

    这条记录 = 「选股层**真的跑完了**」的显式凭据，是终极页三态里 `empty`（跑完但 0 合格）
    可被区分出来的前提。**0 合格照样写**（派单 §三.1 关键条：0 不能导致「什么都不写」）。

    **写入门**（两者都满足才写；任一不满足 ⇒ 不写 ⇒ 消费侧 `_selection_state` 判 ③ `failed`）：
      ① `indicators_ready`：`_wait_indicator_ready()` 返回 True。指标未就绪窗里跑的**不算跑完**
         —— `app/collectors/jobs.py:452-456` 记的 `09-15`/`09-16` 病灶正是这一形态
         （轮次建了、选股侧 0 条，那份 0 样本并非「今日真无合格」）。
      ② `attempted >= _SELECTION_STRATEGY_MIN`：13 条策略**逐条都成功返回**（与 3.55 全 0 告警
         同一前置、同一常量）。

    ⚠️ 已知天花板（**有意**，不是将就）：`attempted` 数的是**成功返回**的条数 —— 某条策略因
    无关原因抛错也会让本轮判「没跑完」（页面显示 ③ 未跑/中断）。依据：DSH 口径「缺失必须响亮」，
    宁可多报一次 ③，也不让「少跑一半」冒充「跑完了」。若日后要放宽，改成 `attempted >= 1`
    并同步改本注 + 派单 §三.3 的互释段。

    返回是否写入（供调用方打可 grep 的日志行）。
    """
    if not (indicators_ready and attempted >= _SELECTION_STRATEGY_MIN):
        # 可 grep 的「不写」理由行：排障时能一眼看出是门拦的，不是崩溃
        logger.warning(
            "进化-选股层完成记录未写（指标就绪=%s，策略成功返回 %d/%d 条）⇒ 当日判「未跑完」",
            indicators_ready, attempted, _SELECTION_STRATEGY_MIN,
        )
        return False
    ran_at = _now()
    # 数据日期：写记录时行情表的最大交易日（与 trade_date 一般相同；不同即说明跑在旧数据上，
    # 这个字段就是为了让这种情形**可查**，不必再去猜）
    as_of = db.execute(select(func.max(KlineDaily.trade_date))).scalar() or today
    row = (
        db.query(SelectionRun).filter(SelectionRun.trade_date == today).first()
    )  # 幂等：同日重跑就地更新（21:00 兜底重跑即走这条）
    if row is None:
        row = SelectionRun(trade_date=today)
        db.add(row)
    row.ran_at = ran_at
    row.qualified_count = int(qualified_count or 0)
    row.as_of = as_of
    row.strategies_attempted = int(attempted)
    row.note = f"指标就绪=是；策略成功返回 {attempted}/{_SELECTION_STRATEGY_MIN} 条"
    return True


def record_daily_strategies() -> dict:
    """记录当日各策略选股快照（幂等 upsert）。收盘后运行（16:00）。"""
    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    if not is_trade_day(today):
        return {"date": today, "recorded": 0, "skipped": "非交易日"}

    env = {}
    db = SessionLocal()
    try:
        env = _snapshot_environment(db)
        records: list[dict] = []
        # 🔴 P0-b（2026-09-16）：本轮**全部策略命中数**台账，供段末「全 0 告警」判定。
        # 键 = 8 条核心选股策略 sid + 5 条行业精选 `industry:<名>`（合 13 条）。
        screener_hit_counts: dict[str, int] = {}

        # 1. 早盘宝（盘前宝锁定结果）—— 关联 morning_pick 填充竞价因子，
        #    供"竞价能力维度独立进化"（按功能属性分组，如量比抢筹/高开/主力流入）。
        try:
            locked = _load_locked("morning", today)
            for it in (locked.get("results") or [])[:10]:
                dims = _morning_dims(db, it.get("symbol"), today)
                records.append(
                    {
                        "strategy_type": "morning",
                        "symbol": it.get("symbol"),
                        "ts_code": it.get("ts_code") or "",
                        "name": it.get("name", ""),
                        "score": it.get("refine_score") or it.get("score"),
                        "direction": it.get("direction", ""),
                        "confidence": it.get("confidence", ""),
                        "trend_level": it.get("trend_level"),
                        "signal_score": it.get("signal_score"),
                        "factors": json.dumps({"morning_dims": dims}, ensure_ascii=False),
                        **_risk_fields(it),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-早盘宝记录失败: %s", exc)

        # 2. 尾盘宝（锁定结果）—— 关联 tail_pick 填充能力维度因子，
        #    供"尾盘宝能力维度独立进化"（tail_dim，2026-08-29 D6①，仿 morning_dim）。
        try:
            locked = _load_locked("tail", today)
            for it in (locked.get("results") or [])[:10]:
                dims = _tail_dims(db, it.get("symbol"), today)
                records.append(
                    {
                        "strategy_type": "tail",
                        "symbol": it.get("symbol"),
                        "ts_code": it.get("ts_code") or "",
                        "name": it.get("name", ""),
                        "score": it.get("composite_score") or it.get("score"),
                        "direction": it.get("direction", ""),
                        "confidence": it.get("confidence", ""),
                        "trend_level": it.get("trend_level"),
                        "signal_score": it.get("signal_score"),
                        "factors": json.dumps({"tail_dims": dims}, ensure_ascii=False),
                        **_risk_fields(it),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-尾盘宝记录失败: %s", exc)

        # 3. 选股器核心策略（收盘后扫描，K 线已定，公平）
        # 🔴 2026-09-16（P1 单 `20260916-2155`）：原写法是「整段一个 try」⇒ 首条策略抛
        # IndicatorNotReady 即**中断整个 for**，其余策略**全部不被尝试**。
        # 实证（logs/calc-20260916.log 20:05:02）：只打了 1 条「进化-选股器记录失败」，
        # 8 条核心策略仅记录到 1 条 —— 闸门的价值是「让缺失响亮」，不能变成**静默截断**。
        # 改为逐条接住：单条异常只跳过该条，其余策略照跑。
        # 🔴 P0（2026-09-17 派单 `20260917-1109` 第 1 步 · 甲案放行的安全网）：先等指标就绪。
        # 超时**不静默**：helper 内打 ERROR，随后下面每条策略的既有前置闸逐条抛错并各打 warning。
        # 2026-09-25：返回值不再丢弃 —— 它同时是「选股层完成记录」的写入门①（见
        # `_record_selection_completion`），故本处**必须**接住。
        indicators_ready = _wait_indicator_ready()
        try:
            from app.services.screener_service import CORE_EVOLUTION_STRATEGIES, run_screener
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-选股器记录失败（导入异常）: %s", exc)
            CORE_EVOLUTION_STRATEGIES, run_screener = [], None

        for sid in CORE_EVOLUTION_STRATEGIES:
            try:
                r = run_screener(strategy_id=sid, limit=10)
                screener_hit_counts[sid] = int(r.get("total") or 0)
                for it in r["results"]:
                    records.append(
                        {
                            "strategy_type": f"screener_{sid}",
                            "symbol": it.get("symbol"),
                            "ts_code": it.get("ts_code") or "",
                            "name": it.get("name", ""),
                            "score": it.get("refine_score"),
                            "direction": it.get("direction", ""),
                            "confidence": it.get("confidence", ""),
                            "trend_level": it.get("trend_level"),
                            "signal_score": it.get("signal_score"),
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                # 可 grep 的理由行：单条跳过、其余策略继续（不是静默，不是整段中断）
                logger.warning("进化-选股器 %s 跳过（异常，不影响其余策略）: %s", sid, exc)

        # 3.5 行业精选（全项目选股板块之一）：成分数 TOP5 行业 × 各 top3 潜质股
        try:
            from app.services.screener_service import list_industries, run_industry_screener

            top_industries = list_industries()[:5]
            for ind in top_industries:
                ind_name = ind.get("industry")
                if not ind_name:
                    continue
                try:
                    r = run_industry_screener(ind_name, limit=3)
                    screener_hit_counts[f"industry:{ind_name}"] = int(r.get("total") or 0)
                    for it in r.get("results", [])[:3]:
                        records.append(
                            {
                                "strategy_type": "industry",
                                "symbol": it.get("symbol"),
                                "ts_code": it.get("ts_code") or "",
                                "name": it.get("name", ""),
                                "score": it.get("refine_score"),
                                "direction": it.get("direction", ""),
                                "confidence": it.get("confidence", ""),
                                "trend_level": it.get("trend_level"),
                                "signal_score": it.get("signal_score"),
                                "factors": json.dumps({"industry": ind_name}, ensure_ascii=False),
                            }
                        )
                except Exception as exc2:  # noqa: BLE001
                    logger.warning("进化-行业精选 %s 失败: %s", ind_name, exc2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-行业精选记录失败: %s", exc)

        # 3.55 🔴 P0-b 全 0 告警（2026-09-16 DSH 派单）
        # 阈值 = **全 13 条（8 核心 + 5 行业）全 0** —— 单条为 0 属正常行情，不报。
        # 「指标未就绪」已由 screener_service.assert_indicator_ready 前置闸拦截（那条路径
        # 在此处表现为条数不足 13 ⇒ 不触发本告警，两闸判据不重叠）。
        # 能走到这里且全 0 = 数据面已就绪但一条票都选不出 ⇒ 真异常，必须响。
        if (
            len(screener_hit_counts) >= _SELECTION_STRATEGY_MIN
            and sum(screener_hit_counts.values()) == 0
        ):
            detail = "、".join(f"{k}=0" for k in screener_hit_counts)
            logger.warning("选股全 0 告警：13 条策略全 0 命中（%s）", detail)
            try:
                from app.collectors.jobs import _notify_agent

                _notify_agent(
                    "⚠️ 选股器全 0 告警",
                    f"{today} 全部 {len(screener_hit_counts)} 条策略命中数均为 0"
                    f"（非「指标未就绪」，前置闸已放行）-> 疑似条件/因子/精选层故障，请排查。\n{detail}",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("选股全 0 告警推送失败: %s", exc)

        # 3.6 微龙战法（产业研究型选股）：读当日 dragon_pick 记录（页面触发生成时）
        try:
            from app.models.dragon_pick import DragonPick

            dragons = db.query(DragonPick).filter(DragonPick.pick_date == today).all()
            for d in dragons[:10]:
                records.append(
                    {
                        "strategy_type": "microdragon",
                        "symbol": d.symbol,
                        "ts_code": d.ts_code,
                        "name": d.name,
                        "score": d.score,
                        "direction": getattr(d, "direction", "") or "",
                        "confidence": getattr(d, "confidence", "") or "",
                        "trend_level": 0,
                        "signal_score": None,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-微龙记录失败: %s", exc)

        # 3.7 A杀反抽（独立进化战法）：观察池股票不进主策略进化（有专属进化机制）
        # 观察池中当日触发"可布局"的标的记入 rebound_trigger，由 rebound 独立进化，
        # 不参与整体策略的 strategy_evolution（选股策略与整体分开）。

        # 3.8 明日关注（复盘多源组合）：读当日 watch_pick 记录（收盘后生成）
        try:
            from app.models.watch_pick import WatchPick

            watches = db.query(WatchPick).filter(WatchPick.watch_date == today).all()
            for w in watches[:10]:
                records.append(
                    {
                        "strategy_type": f"watch_{w.source}",
                        "symbol": w.symbol,
                        "ts_code": w.ts_code,
                        "name": w.name,
                        "score": w.refine_score or w.score,
                        "direction": "watch",
                        "confidence": "中",
                        "trend_level": 0,
                        "signal_score": w.refine_score or w.score,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-明日关注记录失败: %s", exc)

        # 4. 建仓候选（复盘 forecast，收盘后）
        try:
            from app.services.forecast_service import build_forecast

            fc = build_forecast()
            for c in (fc.get("candidates") or [])[:10]:
                records.append(
                    {
                        "strategy_type": "build_candidate",
                        "symbol": c.get("symbol"),
                        "ts_code": c.get("ts_code") or "",
                        "name": c.get("name", ""),
                        "score": c.get("build_score"),
                        "direction": c.get("direction", ""),
                        "confidence": c.get("confidence", ""),
                        "trend_level": (c.get("trend_level") or 0) if c.get("trend_level") is not None else 0,
                        "signal_score": c.get("signal_score"),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-建仓候选记录失败: %s", exc)

        # 统一补全 R 字段（2026-09-22）：给无止损字段的策略（screener_*/industry/watch_*）补齐
        try:
            _filled = _fill_risk_fields(records, db, today)
            if _filled:
                logger.info("进化-补全 R 字段 %d 条（无止损字段的策略）", _filled)
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-补全 R 字段失败（不影响记录）: %s", exc)

        # 幂等 upsert 入库
        recorded = 0
        for rec in records:
            if not rec.get("symbol"):
                continue
            exists = (
                db.query(StrategyEvolution)
                .filter(
                    StrategyEvolution.trade_date == today,
                    StrategyEvolution.strategy_type == rec["strategy_type"],
                    StrategyEvolution.symbol == rec["symbol"],
                )
                .first()
            )
            if exists:
                continue
            db.add(
                StrategyEvolution(
                    trade_date=today,
                    strategy_type=rec["strategy_type"],
                    symbol=rec["symbol"],
                    ts_code=rec.get("ts_code") or "",
                    name=rec.get("name", ""),
                    score=rec.get("score"),
                    environment=env.get("environment", ""),
                    emotion_phase=env.get("emotion_phase", ""),
                    gate=env.get("gate", ""),
                    direction=rec.get("direction", ""),
                    confidence=rec.get("confidence", ""),
                    trend_level=rec.get("trend_level") or 0,
                    signal_score=rec.get("signal_score"),
                    factors=rec.get("factors") or json.dumps({}, ensure_ascii=False),
                    entry_price=rec.get("entry_price"),
                    stop_price=rec.get("stop_price"),
                    risk_pct=rec.get("risk_pct"),
                    created_at=_now(),
                )
            )
            recorded += 1

        # 🔴 选股层完成记录（DSH 派单 `20260925-1921` §三.1）：**与上面同一次 commit 落库**，
        # 保证「有完成记录」与「有选股行」不会分叉（分叉会让页面同时说「跑完了」和「没记录」）。
        # 合格条数走 **jobs.py 同一个量具**（`_screener_record_count`，本轮不复制第二份口径）：
        # 只有同口径，21:00 兜底那两条判据（`jobs.py:460`）才能与本记录互相解释（派单 §三.3）。
        db.flush()  # 先让本事务里的选股行可见，再按 DB 口径数
        from app.collectors.jobs import _screener_record_count

        qualified = _screener_record_count(db, today)
        run_written = _record_selection_completion(
            db,
            today,
            qualified_count=qualified,
            attempted=len(screener_hit_counts),
            indicators_ready=indicators_ready,
        )
        db.commit()
        logger.info(
            "进化-记录：%s 共 %d 条（环境 %s）；选股层完成记录=%s（合格 %d 条／策略成功返回 %d 条）",
            today,
            recorded,
            env.get("environment"),
            "已写" if run_written else "未写",
            qualified,
            len(screener_hit_counts),
        )
        return {
            "date": today,
            "recorded": recorded,
            "environment": env.get("environment"),
            "selection_run_written": run_written,
            "selection_qualified": qualified,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-记录失败: %s", exc)
        return {"date": today, "recorded": 0, "error": str(exc)}
    finally:
        db.close()


def _load_locked(name: str, today: str):
    """读当日锁定结果文件（morning/tail）。"""
    from app.core.config import DATA_DIR

    p = DATA_DIR / name / f"{name}_{today}.json"
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:  # noqa: BLE001
        return {}
    return {}


def _risk_fields(it: dict) -> dict:
    """从选股条目提取 R-multiple 字段（D8⑤）：入场参考/止损/单笔风险%。

    entry 为 [lo, hi] 列表时取下沿；止损必须低于入场且两者为正才有效。
    """
    out = {"entry_price": None, "stop_price": None, "risk_pct": None}
    try:
        entry = it.get("entry")
        if isinstance(entry, (list, tuple)) and entry:
            entry = entry[0]
        stop = it.get("stop")
        e = float(entry) if entry else None
        s = float(stop) if stop else None
        if e and s and 0 < s < e:
            out["entry_price"] = round(e, 2)
            out["stop_price"] = round(s, 2)
            out["risk_pct"] = round((e - s) / e * 100, 2)
    except (TypeError, ValueError):
        pass
    return out


def _fill_risk_fields(records: list[dict], db, today: str) -> int:
    """统一补全 R 字段（2026-09-22 立）：给没有 stop_price 的 rec 补 entry/stop/risk。

    背景：三件套接入只覆盖 morning/tail（其选股结果带 entry/stop）；其余策略
    （screener_*/industry/watch_*）的 strategy_evolution 记录 stop_price=None ⇒
    无法执行「破位快止损」，模拟盘/终极策略只能从 2 个策略选股。

    治法：用当日 `kline_daily` close 作入场价，分线止损 `stop_for_strategy` 算止损价。
    """
    from app.models.kline import KlineDaily
    from app.services.three_piece_config import stop_for_strategy

    need = {r.get("ts_code") for r in records if r.get("stop_price") is None and r.get("ts_code")}
    if not need:
        return 0
    try:
        rows = (
            db.query(KlineDaily.ts_code, KlineDaily.close)
            .filter(KlineDaily.ts_code.in_(list(need)), KlineDaily.trade_date == today)
            .all()
        )
        close_map = {ts: c for ts, c in rows if c is not None}
    except Exception as exc:  # noqa: BLE001
        logger.warning("补全 R 字段读 kline 失败: %s", exc)
        return 0
    filled = 0
    for r in records:
        if r.get("stop_price") is not None:
            continue
        close = close_map.get(r.get("ts_code"))
        if close is None or close <= 0:
            continue
        sl = stop_for_strategy(r["strategy_type"])
        r["entry_price"] = round(float(close), 2)
        r["stop_price"] = round(float(close) * (1 + sl), 2)
        r["risk_pct"] = round(abs(sl) * 100, 2)
        filled += 1
    return filled


def _morning_dims(db, symbol: str, pick_date: str) -> dict:
    """早盘宝个股的竞价能力维度命中集合（供按功能属性独立进化）。

    从 morning_pick 读该股当日 factors（含 量比/高开/主力/5日主力/启动/吸筹/市值/趋势/赚钱效应 等），
    用 FACTOR_GROUPS 判定命中的能力维度，返回 {能力名: 1} 结构（命中集），
    使 master 可按"环境 × 竞价能力维度 × morning"分组进化。
    无法关联（无 morning_pick 记录）时返回空（视为"全部"维度）。
    """
    try:
        from app.models.morning_pick import MorningPick
        from app.services.morning_service import FACTOR_GROUPS

        row = db.execute(
            select(MorningPick).where(
                MorningPick.pick_date == pick_date, MorningPick.symbol == symbol
            )
        ).scalar_one_or_none()
        if row is None:
            return {}
        try:
            factors = json.loads(row.factors or "{}")
        except Exception:  # noqa: BLE001
            factors = {}
        dims = {}
        for fname, fkey, pred in FACTOR_GROUPS:
            try:
                v = factors.get(fkey)
                if pred(v):
                    dims[fname] = 1
            except Exception:  # noqa: BLE001
                continue
        return dims
    except Exception:  # noqa: BLE001
        return {}


def _tail_dims(db, symbol: str, pick_date: str) -> dict:
    """尾盘宝个股的能力维度命中集合（D6①，2026-08-29，仿 _morning_dims）。

    从 tail_pick.factors 读选股时落库的 tail_dims 命中集（含原始因子，可直接重算）；
    优先用落库的 tail_dims，缺失时按 TAIL_FACTOR_GROUPS 从原始因子重建。
    无法关联（无 tail_pick 记录/历史无 factors）返回空（视为"全部"维度）。
    """
    try:
        from app.models.tail_pick import TailPick
        from app.services.tail_service import TAIL_FACTOR_GROUPS

        row = db.execute(
            select(TailPick).where(
                TailPick.pick_date == pick_date, TailPick.symbol == symbol
            )
        ).scalar_one_or_none()
        if row is None:
            return {}
        try:
            factors = json.loads(row.factors or "{}")
        except Exception:  # noqa: BLE001
            factors = {}
        dims = factors.get("tail_dims") or {}
        if not dims:
            dims = {}
            for fname, fkey, pred in TAIL_FACTOR_GROUPS:
                try:
                    v = factors.get(fkey)
                    if pred(v):
                        dims[fname] = 1
                except Exception:  # noqa: BLE001
                    continue
        return dims
    except Exception:  # noqa: BLE001
        return {}


def _next_kline(db, ts_code: str, base_date: str, offset: int):
    """选股日 base_date 后第 offset 个交易日的 K 线（含 base_date 当日为第 0 天）。"""
    rows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date > base_date)
            .order_by(KlineDaily.trade_date.asc())
            .limit(offset)
        )
        .scalars()
        .all()
    )
    if len(rows) >= offset:
        return rows[offset - 1]
    return None


def _next_klines(db, ts_code: str, base_date: str, n: int):
    """选股日 base_date **之后**的前 n 个交易日 K 线（升序，供前向收益累乘）。"""
    return (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date > base_date)
            .order_by(KlineDaily.trade_date.asc())
            .limit(n)
        )
        .scalars()
        .all()
    )


def pending_backfill_query(db):
    """待回填队列查询（生产路径与验收脚本**共用同一表达式**，防验收方自抄一份条件而漂移）。

    抽出为独立函数的唯一目的是「可编译验收」（单 `20260914-2035` 验收线①）：
    编译后 SQL 须含 `EXISTS` 且**不含** `NOT (EXISTS`。
    """
    return (
        db.query(StrategyEvolution)
        .filter(or_(StrategyEvolution.pct_1d.is_(None), StrategyEvolution.pct_3d.is_(None), StrategyEvolution.pct_5d.is_(None)))
        .filter(
            or_(
                StrategyEvolution.ts_code.is_(None),
                StrategyEvolution.ts_code == "",
                exists().where(
                    and_(
                        KlineDaily.ts_code == StrategyEvolution.ts_code,
                        KlineDaily.trade_date == StrategyEvolution.trade_date,
                    )
                ),
            )
        )
        .order_by(StrategyEvolution.trade_date.asc())
    )


def backfill_evolution() -> int:
    """回填未回填记录的 1/3/5 日实际表现（按选股日 + 后续 K 线）。

    修复：pending 条件从「仅 pct_1d 为空」改为「pct_1d 或 pct_3d 任一为空」——
    否则 pct_1d 已回填的记录（如 8-17 选股）永远不会再进入队列，
    pct_3d/pct_5d 永远无法回填，导致中枢进化永远「暂无已回填样本」。
    """
    db = SessionLocal()
    try:
        # 🔴 2026-09-14 DSH：「选股日该股无 K 线」的行从待回填队列里摘掉。
        # 这些行是**停牌不可测**（源里同样没有那几天，重取是空操作，已实测 4/4），永远填不上，
        # 却因「任一收益列为空」每轮都被重算 = 永久无效功（库内实测 330 行）。
        # 用 EXISTS 关联 `kline_daily` **保留**「选股日有 K 线」的行，**不改表结构**。
        # ⚠️ ts_code 为空的行（build_candidate 只写 symbol）保留原路径（由 _resolve_ts 兜底），
        #    不在此处误杀——否则会把它变成永远不进队列。
        # ⚠️ 2026-09-14 缺陷修复（单 `20260914-2035`）：此处原写作 `~exists()`（语义与本节注释**相反**）
        #    ⇒ 队列里装的全是**没有**选股日 K 线的行、真正该补的整批被排除（实测 342 行入队、
        #    可填 0 行；而 273 行该补的被排除，其中 218 格窗口已满）。已改回 `exists()`。
        #    回归：`backend/tests/test_backfill_filter_inversion.py`（修前 FAIL / 修后 PASS）。
        pending = pending_backfill_query(db).all()
        # 日志可分辨「没活干」与「没干活」（单 `20260914-2035` 交付物 ③）：
        #   pending  = 进入队列的行数（= 真正有活可干的行数）
        #   filled   = **至少写成一个字段**的行数
        #   skipped  = 入队但一个字段都没写成的行数（_resolve_ts 失败 / 选股日无 K 线 / 窗口未满）
        # 旧日志只在 filled>0 时打 `进化-回填：N 条` ⇒ pending=0 与 filled=0 无声无差别。
        # ⚠️ 口径变更留痕：原 `filled` 实为「**处理过的行数**」（过了 sel_row 检查就 +1，
        #    与该行是否真写出值无关）⇒ 修后队列正常时恒等于 pending、skipped 恒 0，日志依旧分不清。
        #    本单按要求把它改为「真正写成的行数」；返回值语义随之变化（已 grep：无调用方读该返回值）。
        pending_n = len(pending)
        filled = 0
        processed = 0
        for ev in pending:
            ts = ev.ts_code or _resolve_ts(ev.symbol)
            if not ts:
                continue
            sel_row = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == ts, KlineDaily.trade_date == ev.trade_date)
                )
                .scalar_one_or_none()
            )
            if sel_row is None or not sel_row.close:
                continue
            sel_close = sel_row.close
            # pct_N = 选股日后 N 个交易日的累计收益（复权红线：Π(1+pct_chg/100)，禁 close 比值）
            # 依据 decisions/2026-09-11-price-caliber-adjustment.md：close 是混合序列，
            # 跨除权日比值造假收益（301237.SZ 08-31→09-01：假 -29.01% vs 真 -1.27%）。
            kl = _next_klines(db, ts, ev.trade_date, 5)
            # 🔴 2026-09-13 DSH 修复：**绝不用 None 覆盖已有回填值**。
            # 亲验到的真实事故（备份对照，唯一定位）：
            #   `strategy_evolution` 里 trade_date=2026-09-07 的 126 行，因 `pct_5d` 窗口
            #   到数据末日（09-11）为止**永远填不满** ⇒ 每轮回填都被判 pending；
            #   而本处原先**无条件赋值**，09-12 夜间断网后 `kline_daily` 短暂不全的那一次，
            #   `_next_klines` 返回空序列 → `forward_return_pct` 返回 None → 把**已回填好的
            #   104 行 pct_1d/pct_3d 就地写成 None**（pct_1d 121→17、pct_3d 120→17，
            #   其余 16 个交易日分毫未动；行数与 created_at 均未变 ⇒ 是覆盖不是重建）。
            # ⇒ 取不到值就**保持原值**：宁可暂缺，不可把有变成没有。
            wrote = False
            v1 = forward_return_pct(kl, 1)
            if v1 is not None:
                wrote = wrote or ev.pct_1d is None  # 「写成」只认「空格被填上」，重写同值不算
                ev.pct_1d = v1
                # R 倍数（D8⑤）：1 日收益 / 单笔风险%（风险=入场与止损的距离）
                if ev.risk_pct and ev.risk_pct > 0:
                    ev.r_1d = round(v1 / ev.risk_pct, 2)
            v3 = forward_return_pct(kl, 3)
            if v3 is not None:
                wrote = wrote or ev.pct_3d is None
                ev.pct_3d = v3
                ev.win_3d = 1 if v3 > 0 else 0
                ev.hit_3d = 1 if v3 >= HIT_3D_THRESHOLD else 0
            v5 = forward_return_pct(kl, 5)
            if v5 is not None:
                wrote = wrote or ev.pct_5d is None
                ev.pct_5d = v5
            # max_5d（后续 5 个交易日内最高涨幅；满 5 个交易日才统计，统一用 high 口径）
            # ⚠️ 残留：high 同样来自混合序列，无法用 pct_chg 还原盘中高点 ⇒ 本字段未随本单改正（见回执局限）
            if len(kl) >= 5:
                max_high = None
                for kk in kl[:5]:
                    if kk and kk.high:
                        p = (kk.high - sel_close) / sel_close * 100
                        if max_high is None or p > max_high:
                            max_high = p
                if max_high is not None:
                    wrote = wrote or ev.max_5d is None
                    ev.max_5d = round(max_high, 2)
            if wrote:
                filled += 1
            processed += 1
            if processed % 100 == 0:
                db.flush()
        db.commit()
        # 无条件打日志（含 pending=0）——否则「没活干」与「没干活」在日志里长得一样
        logger.info("进化-回填：pending=%d filled=%d skipped=%d", pending_n, filled, pending_n - filled)
        return filled
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-回填失败: %s", exc)
        return 0
    finally:
        db.close()


def _resolve_ts(symbol: str) -> str:
    """解析 6 位代码为 ts_code；按代码前导判断交易所，避免沪市被误判 .SZ。"""
    try:
        from app.services.stock_service import resolve_ts_code

        resolved = resolve_ts_code(symbol)
        if resolved:
            return resolved
    except Exception:  # noqa: BLE001
        pass
    s = str(symbol or "")
    if not s:
        return ""
    if s.startswith(("4", "8", "92")):
        return f"{s}.BJ"
    if s.startswith(("6", "9")):
        return f"{s}.SH"
    return f"{s}.SZ"


def refine_skills() -> dict:
    """按 环境×策略 分组提炼技能（胜率/达标率 → 强化/稳定/观察/淘汰）。

    两级架构（2026-08-28）：L2 总技能 skill_key='all'（跨板块）+ L1 板块级技能
    skill_key='board:<板块>'（样本≥MIN_SAMPLES 才写，防碎样本噪声）。
    """
    from app.services.master_strategy_service import _board_of

    db = SessionLocal()
    try:
        updated = 0
        # 必胜严格度 B（2026-10-14 拍板）：市场基准正收益率（lift 判据的分母）。
        # 取数失败回退旧绝对门判档（向后兼容，不阻断进化）。
        try:
            from app.services.master_strategy_service import _market_win_3d

            _mkt_win = _market_win_3d(db)
        except Exception as exc:  # noqa: BLE001
            logger.warning("市场基准取数失败（回退旧判档）：%s", exc)
            _mkt_win = None

        def _eval_items(items: list[StrategyEvolution], stype: str) -> tuple[int, float, float, float, list] | None:
            """按周期窗口评估，返回 (n, win_rate, hit_rate, avg3, items_e)；窗口未积累返回 None。"""
            from app.services.trading_style import eval_window

            win_meta = eval_window(stype)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0:
                return None
            wins = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            hits = sum(1 for x in items_e if (getattr(x, hit_field, None) or 0) >= hit_thr)
            _avg3_vals = [x.pct_3d for x in items_e if getattr(x, "pct_3d", None) is not None]
            avg3 = (sum(_avg3_vals) / len(_avg3_vals)) if _avg3_vals else 0.0
            return n, round(wins / n * 100, 1), round(hits / n * 100, 1), avg3, items_e

        def _expectancy(items_e: list[StrategyEvolution]) -> float | None:
            """E(R) 期望值（D8⑤，2026-08-30）：胜率×平均盈利R − 败率×1R。

            R-multiple（Van Tharp）：每笔结果以初始风险 1R 计。E(R)<0 = 负期望，
            任何仓位管理都救不活——"胜率会骗人，期望R不会"。r_1d 样本≥5 才计算。
            """
            rs = [x.r_1d for x in items_e if getattr(x, "r_1d", None) is not None]
            if len(rs) < 5:
                return None
            wins = [r for r in rs if r > 0]
            losses = [abs(r) for r in rs if r <= 0] or [1.0]
            win_rate = len(wins) / len(rs)
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = sum(losses) / len(losses)
            return round(win_rate * avg_win - (1 - win_rate) * avg_loss, 3)

        def _write_skill(env: str, stype: str, skill_key: str, items: list[StrategyEvolution],
                         min_samples: int = 0) -> int:
            """按 skill_key 计算并 upsert 一条技能；返回是否写入。"""
            from app.services.master_strategy_service import INDEPENDENT_FUNCTIONS, INDEPENDENT_TACTICS

            ev = _eval_items(items, stype)
            if ev is None:
                return 0
            n, win_rate_3d, hit_rate, avg3, items_e = ev
            if n < min_samples:
                return 0
            if stype in INDEPENDENT_TACTICS or (stype in INDEPENDENT_FUNCTIONS and skill_key == "all"):
                # 独立战法 / 独立功能整体层：状态"独立"、权重中性 1.0（仅参考记录，不进终极进化判定）
                status, weight = "独立", 1.0
            else:
                # 判档阈值真源 = trading_style.EVOLUTION_TARGETS（见 _skill_status_weight 头注）
                status, weight = _skill_status_weight(win_rate_3d, hit_rate, n, win_benchmark=_mkt_win)
            # E(R) 期望值评估（D8⑤，2026-08-30）：负期望强制降为观察——胜率会骗人、期望R不会。
            # 只降不升（保守）：E(R)≥0.15 的强化判定等数据积累后按回测固化（宁缺毋滥）。
            er_note = ""
            er = _expectancy(items_e)
            if er is not None:
                er_note = f" / E(R)={er:+.2f}R"
                if er < 0 and status in ("强化", "稳定"):
                    status, weight = "观察", 0.8
                    er_note += "（负期望，强制观察）"
            skill_name = f"{env}市 · {stype}" + (f" · {skill_key}" if skill_key != "all" else "")
            desc = (
                f"环境={env}，策略={stype}，技能={skill_key}，样本 {n}："
                f"3日胜率 {win_rate_3d}% / 达标率 {hit_rate}% / 均收益 {avg3:+.2f}%{er_note}"
            )
            exist = (
                db.query(EvolutionSkill)
                .filter(
                    EvolutionSkill.environment == env,
                    EvolutionSkill.strategy_type == stype,
                    EvolutionSkill.skill_key == skill_key,
                )
                .first()
            )
            if exist:
                exist.sample_count = n
                exist.win_rate_3d = win_rate_3d
                exist.hit_rate_3d = hit_rate
                exist.avg_3d = round(avg3, 2)
                exist.status = status
                exist.weight = weight
                exist.description = desc
                exist.last_updated = _now()
            else:
                db.add(
                    EvolutionSkill(
                        environment=env, strategy_type=stype, skill_key=skill_key,
                        skill_name=skill_name, description=desc,
                        criteria=json.dumps({"hit_3d_threshold": HIT_3D_THRESHOLD, "min_samples": MIN_SAMPLES}, ensure_ascii=False),
                        sample_count=n, win_rate_3d=win_rate_3d, hit_rate_3d=hit_rate,
                        avg_3d=round(avg3, 2), status=status, weight=weight, last_updated=_now(),
                    )
                )
            return 1

        # 分组：environment + strategy_type（L2 总技能）
        groups: dict[tuple[str, str], list[StrategyEvolution]] = {}
        for ev in (
            db.query(StrategyEvolution)
            .filter(StrategyEvolution.pct_3d.isnot(None))
            .all()
        ):
            key = (ev.environment or "全部", ev.strategy_type)
            groups.setdefault(key, []).append(ev)

        for (env, stype), items in groups.items():
            # 估值口径污染隔离闸（DSH 09-16 裁定）：冻结期该策略样本只读不参与 ⇒
            # 整体跳过（含 L1 板块级），既有 evolution_skill 行**不刷新**（保留、不置 0、不删行）
            items, _diag = contamination_gate(stype, items)
            if not items:
                logger.info("进化-提炼·估值口径冻结：%s 本轮不参与（%s；剔除污染样本 %d 条）",
                            stype, _diag["reason"], _diag["dirty_n"])
                continue
            updated += _write_skill(env, stype, "all", items, min_samples=0)

            # L1 板块级技能（真实板块；morning_dim/全部 不重复写）
            board_groups: dict[str, list[StrategyEvolution]] = {}
            for ev in items:
                if stype == "industry":
                    try:
                        bd = json.loads(ev.factors or "{}").get("industry", "全部")
                    except Exception:  # noqa: BLE001
                        bd = "全部"
                elif stype == "morning":
                    dims = {}
                    try:
                        dims = json.loads(ev.factors or "{}").get("morning_dims", {})
                    except Exception:  # noqa: BLE001
                        dims = {}
                    bd = f"morning_dim:{list(dims.keys())[0]}" if dims else "全部"
                else:
                    bd = _board_of(db, ev.ts_code)
                # `未分类` = `_board_of()` 无映射（含空 ts_code）的兜底桶，与参数侧同口径剔除
                # （`strategy_evolve_params.py:463`）；否则同批样本参数侧不进池、技能侧却单独进化。
                if bd not in ("全部", "未分类") and not bd.startswith("morning_dim:"):
                    board_groups.setdefault(bd, []).append(ev)
            for bd, bitems in board_groups.items():
                updated += _write_skill(env, stype, f"board:{bd}", bitems, min_samples=MIN_SAMPLES)

        db.commit()
        logger.info("进化-提炼：%d 个技能分组", updated)
        return {"skills": updated}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-提炼失败: %s", exc)
        return {"skills": 0, "error": str(exc)}
    finally:
        db.close()


def run_evolution() -> dict:
    """每日进化全流程：记录当日 → 回填到期 → 提炼技能。"""
    rec = record_daily_strategies()
    filled = backfill_evolution()
    refined = refine_skills()
    return {"recorded": rec, "backfilled": filled, "refined": refined}


def get_evolution_dashboard() -> dict:
    """进化仪表盘：技能库 + 最近记录统计。"""
    db = SessionLocal()
    try:
        skills = (
            db.query(EvolutionSkill)
            .order_by(EvolutionSkill.status.desc(), EvolutionSkill.sample_count.desc())
            .limit(50)
            .all()
        )
        total_records = db.query(StrategyEvolution).count()
        filled = db.query(StrategyEvolution).filter(StrategyEvolution.pct_3d.isnot(None)).count()
        recent = (
            db.query(StrategyEvolution.trade_date)
            .distinct()
            .order_by(StrategyEvolution.trade_date.desc())
            .limit(5)
        ).all()
        return {
            "skills": [
                {
                    "environment": s.environment,
                    "strategy_type": s.strategy_type,
                    "skill_name": s.skill_name,
                    "description": s.description,
                    "sample_count": s.sample_count,
                    "win_rate_3d": s.win_rate_3d,
                    "hit_rate_3d": s.hit_rate_3d,
                    "avg_3d": s.avg_3d,
                    "status": s.status,
                    "weight": s.weight,
                    "last_updated": s.last_updated,
                }
                for s in skills
            ],
            "total_records": total_records,
            "filled_records": filled,
            "recent_dates": [r[0] for r in recent],
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()


def line_progress(db=None, min_samples: int = 20) -> list[dict]:
    """进化理想·三线达标进度（Q1，2026-09-01 老大拍板定稿）。

    短线/波段/长线各自的 胜率/盈亏比/E(R) 当前值与达标判定，
    达标线 = trading_style.LINE_TARGETS（**判据 v2**，2026-09-11 老大拍板：短线**取消胜率门槛**、
    改绑 strict 闸门 + 盈亏比>1.5 + E(R)>0；波段 45% / 长线 40% 维持三条件不变。
    渲染一律用 `conditions_total`，勿硬编码 /3）。

    口径：每条线按 TRADING_STYLES 策略集合汇总 strategy_evolution 已回填记录；
    各策略按自身周期窗口（eval_window.eval_field）取表现字段；
    胜率 = 字段 >0 占比；盈亏比 = 平均盈利/平均亏损；E(R) ≈ 字段均值。
    样本 < min_samples → insufficient（数据不足态，对齐豆包原型口径）。
    """
    from app.models.evolution import StrategyEvolution
    from app.services.trading_style import (
        TRADING_STYLES,
        eval_window,
        get_field_value,
        evaluate_line,
    )

    own = db is None
    if own:
        db = SessionLocal()
    try:
        out: list[dict] = []
        for line, meta in TRADING_STYLES.items():
            vals: list[float] = []
            for st in meta["strategies"]:
                field = eval_window(st)["eval_field"]
                rows = (
                    db.query(StrategyEvolution)
                    .filter(StrategyEvolution.strategy_type == st)
                    .all()
                )
                for r in rows:
                    v = get_field_value(r, field)
                    if v is not None:
                        vals.append(float(v))
            n = len(vals)
            targets = evaluate_line(line, None, None, None)
            if n < min_samples:
                out.append({
                    "line": line, "label": meta["label"], "n": n,
                    "insufficient": True,
                    "win_rate": None, "payoff": None, "avg_ret": None,
                    "passed": 0, "all_passed": False, "targets": targets,
                })
                continue
            wins = [v for v in vals if v > 0]
            losses = [abs(v) for v in vals if v <= 0]
            win_rate = len(wins) / n
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = sum(losses) / len(losses) if losses else 0.0
            payoff = (avg_win / avg_loss) if avg_loss > 0 else None
            avg_ret = sum(vals) / n
            ev = evaluate_line(line, win_rate * 100, payoff, avg_ret)
            out.append({
                "line": line, "label": meta["label"], "n": n,
                "insufficient": False,
                "win_rate": round(win_rate * 100, 1),
                "payoff": round(payoff, 2) if payoff is not None else None,
                "avg_ret": round(avg_ret, 2),
                "passed": ev["passed"], "all_passed": ev["all_passed"],
                "targets": ev,
            })
        return out
    finally:
        if own:
            db.close()
