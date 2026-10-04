"""复盘报告服务：生成每日复盘报告（市场概览 + 今日信号 + 明日关注 + 策略胜率）。

报告结构：
- market:   市场温度/涨跌分布/主要指数（复用 market_service）
- signals:  今日买入信号股票（核心策略命中 + 信号方向）
- watch:    明日关注（选股器结果）
- strategy_stats: 各策略近1年抽样回测胜率/收益（复用 backtest_service）
"""
import datetime as dt
import random

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.services.backtest_service import COST_CALIBER, run_backtest
from app.services.market_service import get_external, get_overview
from app.services.screener_service import STRATEGIES, run_screener
from app.services.signal_service import get_signal

logger = get_logger("report_service", "calc")

# 复盘使用的核心策略（含"多头"倾向的策略）
CORE_STRATEGIES = ["trend_follow", "pullback", "bottom_reversal"]

# 胜率抽样股票池（代码前缀稳定、流动性好的样本）
SAMPLE_POOL = [
    "000001.SZ", "000002.SZ", "000063.SZ", "000333.SZ", "000651.SZ",
    "000858.SZ", "002415.SZ", "300750.SZ", "600000.SH", "600030.SH",
    "600036.SH", "600519.SH", "601318.SH", "601398.SH", "601899.SH",
]

# 进回测样本池的最小历史行数（≈1 年交易日 · 2026-09-17 单 `20260917-0615` 裁定①）：
# 长周期指标（如 250 日）在行数不足时恒为 NaN ⇒ 该策略恒少 1 个样本，是**统计偏差**而非显示问题。
MIN_HISTORY_ROWS = 250


def _eligible_sample_pool() -> list[str]:
    """过滤样本池：历史行数 < MIN_HISTORY_ROWS 的股票排除，并打一行可 grep 的理由。

    理由行格式统一为 `跳过 <code>：历史行数 <n> < 250`（与裁定② 的「接住 + 理由行」同一口径）。
    一次 group-by 查完（15 只），不逐只开查询。
    """
    db = SessionLocal()
    try:
        rows = db.execute(
            select(KlineDaily.ts_code, func.count())
            .where(KlineDaily.ts_code.in_(SAMPLE_POOL))
            .group_by(KlineDaily.ts_code)
        ).all()
    finally:
        db.close()
    counts = {code: int(n) for code, n in rows}

    pool: list[str] = []
    for code in SAMPLE_POOL:
        n = counts.get(code, 0)
        if n < MIN_HISTORY_ROWS:
            logger.warning("跳过 %s：历史行数 %d < %d", code, n, MIN_HISTORY_ROWS)
            continue
        pool.append(code)
    return pool


def generate_report(date: str = "") -> dict:
    """生成指定日期（默认今天）的复盘报告。

    保护（保证复盘准确）：复盘仅在收盘后（工作日 15:00 起）生成；
    盘中返回 is_ready=false（不生成盘中复盘，避免盘中数据不完整误导）。
    """
    from app.utils.trade_calendar import is_trade_day

    date = date or dt.date.today().isoformat()
    now = dt.datetime.now()
    today = dt.date.today().isoformat()
    # 历史日期复盘（非今天）始终允许（当日已收盘，数据完整）
    if date == today and not (is_trade_day(today) and now.time() >= dt.time(15, 0)):
        pending_reason = "非交易日" if not is_trade_day(today) else "尚未收盘"
        return {
            "date": date,
            "generated_at": now.isoformat(timespec="seconds"),
            "is_ready": False,
            "reason": pending_reason,
            "available_time": "15:00",
            "market": None,
            "signals": [],
            "watch": [],
            "strategy_stats": [],
            "forecast": None,
        }

    # 1. 市场概览
    market = None
    try:
        market = get_overview()
    except Exception as exc:  # noqa: BLE001
        logger.warning("市场概览获取失败: %s", exc)

    # 2. 今日信号（核心策略命中股票 + 信号方向，硬门槛 + 打分排序）
    signals = _collect_signals(limit=12)

    # 3. 明日关注（多源组合，指定日期生成）
    watch = _collect_watch(limit=15, date=date)

    # 4. 策略胜率统计（抽样回测）
    strategy_stats = _compute_strategy_stats()

    # 5. 操作预判（大盘指引 + 持仓操作 + 建仓候选二次分析；历史日期视为已收盘可生成）
    forecast = None
    try:
        from app.services.forecast_service import build_forecast

        forecast = build_forecast(date=date)
    except Exception as exc:  # noqa: BLE001
        logger.warning("操作预判生成失败: %s", exc)

    return {
        "date": date,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "is_ready": True,
        "market": market,
        "signals": signals,
        "watch": watch,
        "strategy_stats": strategy_stats,
        "forecast": forecast,
    }


def _collect_signals(limit: int = 10) -> list[dict]:
    """收集今日信号：跑核心策略（已深度精选≤10），合并去重，由每日策略自我进化数据产出。

    逻辑加硬（保证信号质量）+ 打分排序 + 进化加权：
    - 硬门槛：六维信号分 ≥ 10（偏多）、精选分 ≥ 55、趋势共振 ≥ 3 星、置信 强/中
    - 进化闭环：从 strategy_skill_weight 读取当前环境下各策略权重——
      强化策略（胜率≥55%）信号加权（×1.3），淘汰策略（胜率<40%）自动剔除，
      稳定/观察策略按权重调整；今日信号即由进化后的策略优先级产出
    - 信号强度分 = 精选分×0.5×权重 + 信号分归一化×0.25 + 共振星×3 + 置信加成
    - 按强度分降序，取 limit
    """
    from app.services.master_strategy_service import get_strategy_weight
    from app.services.market_environment_service import get_market_environment

    env = "全部"
    try:
        env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        pass

    seen: dict[str, dict] = {}
    for sid in CORE_STRATEGIES:
        try:
            # 进化权重：强化>1 加分；淘汰(<1 且状态淘汰)直接跳过；默认 1.0
            w = get_strategy_weight(environment=env, strategy_type=f"screener_{sid}")
            if w < 0.5:  # 淘汰策略：权重 0.3 → 信号不纳入（宁缺毋滥）
                logger.info("今日信号：策略 %s 已淘汰（权重 %.2f），跳过", sid, w)
                continue
            r = run_screener(strategy_id=sid, limit=10)
            for item in r["results"]:
                ts_code = item.get("ts_code") or item.get("symbol", "")
                if not ts_code:
                    continue
                direction = item.get("direction", "hold")
                signal_score = item.get("signal_score") or 0
                refine_score = item.get("refine_score") or 0
                trend_level = item.get("trend_level") or 0
                confidence = item.get("confidence", "")
                # 硬门槛：偏多 + 精选分达标 + 共振达标 + 置信达标
                if direction not in ("buy", "hold"):
                    continue
                if signal_score < 10:
                    continue
                if refine_score < 55:
                    continue
                if trend_level < 3:
                    continue
                if confidence not in ("强", "中"):
                    continue
                # 信号强度分（打分排序依据；进化权重乘入精选分）
                conf_bonus = {"强": 8, "中": 4}.get(confidence, 0)
                weighted_refine = refine_score * w
                strength = round(weighted_refine * 0.5 + max(0, signal_score) / 100 * 25 + trend_level * 3 + conf_bonus, 1)
                if ts_code in seen and seen[ts_code]["strength"] >= strength:
                    continue
                seen[ts_code] = {
                    "symbol": item.get("symbol", ts_code),
                    "name": item.get("name", ""),
                    "ts_code": ts_code,
                    "strategy": sid,
                    "direction": direction,
                    "score": signal_score,
                    "trend": item.get("trend_label", ""),
                    "reasons": item.get("reasons", []),
                    "refine_score": refine_score,
                    "trend_level": trend_level,
                    "confidence": confidence,
                    "strength": strength,
                    "weight": w,  # 进化权重（前端展示来源强度）
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("策略 %s 信号收集失败: %s", sid, exc)

    # 按信号强度分降序（打分排序），买入方向优先
    items = list(seen.values())
    items.sort(key=lambda x: (x["direction"] == "buy", x.get("strength") or 0), reverse=True)
    return items[:limit]


def _collect_watch(limit: int = 10, date: str = "") -> list[dict]:
    """明日关注：多源组合（趋势组 + 反转组 + 动能组），收盘后扫描，随每日复盘更新。

    由 tomorrow_watch_service.build_tomorrow_watch() 生成：
    - 趋势组：强势突破 / 回踩低吸 / 趋势跟随
    - 反转组：底部反转 / 超跌反弹
    - 动能组：当日涨停梯队 / 放量强势
    打分排序取 TOP N，落库 watch_pick 供回填与自我进化。
    date 传入历史日期可补生成历史复盘对应的明日关注。
    """
    from app.services.tomorrow_watch_service import build_tomorrow_watch

    try:
        r = build_tomorrow_watch(limit=limit, date=date)
        if not r.get("is_ready"):
            return []
        return r.get("items") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("明日关注生成失败: %s", exc)
        return []


def _compute_strategy_stats(backtest_days: int = 250) -> list[dict]:
    """各策略抽样回测胜率统计。

    对每个内置策略，从样本池随机抽 3 只股票回测近 backtest_days 天，
    汇总平均胜率/平均收益/总交易数。
    """
    stats_list = []
    rng = random.Random(42)  # 固定种子保证可复现
    pool = _eligible_sample_pool()  # 过滤短历史股（裁定①）：过滤后的池才是抽样域

    for sid, meta in STRATEGIES.items():
        conds = meta["conditions"]
        if not pool:
            # 「池被过滤空」与「回测全炸」是两种状态 ⇒ 不压成同一个 error（防一个读数两种状态）
            stats_list.append(
                {
                    "id": sid,
                    "name": meta["name"],
                    "traded": False,
                    "error": f"样本池为空（SAMPLE_POOL {len(SAMPLE_POOL)} 只历史行数均 < {MIN_HISTORY_ROWS}）",
                }
            )
            continue
        sample = rng.sample(pool, min(3, len(pool)))
        results = []
        for ts_code in sample:
            try:
                r = run_backtest(
                    ts_code=ts_code,
                    conditions=conds,
                    start_date=(dt.date.today() - dt.timedelta(days=backtest_days)).isoformat(),
                )
                if "error" not in r:
                    results.append(r["stats"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("回测 %s %s 失败: %s", sid, ts_code, exc)

        if not results:
            # 🔴 2026-09-16（P1 单 `20260916-2155`）：原写法把所有样本都回测失败的情况
            # 直接归成 `traded: False`（=「该策略无交易」）—— 这正是「把异常静默吞成空」。
            # 现在区分开：带 `error` 字段，报告层/巡检可据此分辨「真无交易」与「回测全炸」。
            stats_list.append(
                {
                    "id": sid,
                    "name": meta["name"],
                    "traded": False,
                    "error": f"全部 {len(sample)} 个样本回测失败（非「无交易」；详见日志「回测 {sid}」）",
                }
            )
            continue

        n = len(results)
        avg_win_rate = sum(r["win_rate"] for r in results) / n
        avg_return = sum(r["total_return"] for r in results) / n
        avg_pf = sum(r["profit_factor"] for r in results) / n
        avg_dd = sum(r["max_drawdown"] for r in results) / n
        total_trades = sum(r["trade_count"] for r in results)

        stats_list.append(
            {
                "id": sid,
                "name": meta["name"],
                "traded": True,
                "samples": n,
                "avg_win_rate": round(avg_win_rate, 1),
                "avg_return": round(avg_return, 1),
                "avg_profit_factor": round(avg_pf, 2),
                "avg_max_drawdown": round(avg_dd, 1),
                "total_trades": total_trades,
                "period_days": backtest_days,
                # 成本口径标注（r512 · DSH 裁定 20261004-0256 §一.2）：报告侧同带，
                # 提示该组数字为简化口径、与 market_rules 精确档不可横比。
                "caliber": COST_CALIBER,
            }
        )

    return stats_list
