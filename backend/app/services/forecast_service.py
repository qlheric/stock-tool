"""操作预判服务（复盘核心）：若出现什么信号该进行什么操作。

结合全部能力做"信号 → 操作"的预判：
- 持仓：复用 position_signal（趋势破坏/移动止损/跌破止损/情绪退潮/临近止盈）
        + 六维信号（get_signal 方向/分数/置信）+ 趋势共振 + 短线超买
        → 持有/加仓/减仓/止损离场/分批止盈/波段持有/做T降成本
- 建仓候选：早盘宝/盘尾宝入选股票做二次分析（六维+趋势+价位+环境乘数）
        → 建议建仓/轻仓试探/等待回调/观察/不建议（⭐建议建仓 明显标注）
- 大盘指引：市场环境（牛/熊/震荡）+ 情绪 → 仓位总纲 + 类型股票操作偏好

原则：与项目"少亏 > 选股"一致 —— 卖出信号优先、建仓宁缺毋滥（无合适则空）。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.emotion import EmotionDaily
from app.models.indicator import IndicatorDaily
from app.models.morning_pick import MorningPick
from app.models.sim import SimPosition
from app.models.tail_pick import TailPick

logger = get_logger("forecast", "calc")

# ---------------- 操作常量 ----------------
OP_BUILD = "建议建仓"
OP_TRIAL = "轻仓试探"
OP_WAIT = "等待回调"
OP_WATCH = "观察"
OP_AVOID = "不建议"
OP_HOLD = "继续持有"
OP_ADD = "加仓"
OP_REDUCE = "减仓"
OP_STOP_OUT = "止损离场"
OP_TAKE_PROFIT = "分批止盈"
OP_SWING = "波段持有"
OP_T = "做T降成本"

# 操作级别（前端颜色）：danger 红 / warn 橙 / info 灰 / good 绿 / build 金
LVL_DANGER = "danger"
LVL_WARN = "warn"
LVL_INFO = "info"
LVL_GOOD = "good"
LVL_BUILD = "build"

_ENV_CN = {"牛": "牛", "熊": "熊", "震荡": "震荡", "unknown": "数据不足"}


# ---------------- 大盘操作指引 ----------------

def judge_market_guide(
    env: str,
    multiplier: float,
    emotion_score: float | None = None,
    emotion_phase: str = "",
) -> dict:
    """大盘操作总纲：环境 → 仓位建议 + 类型股票操作偏好 + 一句话结论。"""
    if env == "牛":
        position_advice = "可重仓（6-8 成）：趋势向上，回踩加仓"
    elif env == "熊":
        position_advice = "空仓或轻仓（≤2 成）：防守为主，只做超跌反弹快进快出"
    elif env == "震荡":
        position_advice = "半仓以内（3-5 成）：高抛低吸，不满仓不空仓"
    else:
        position_advice = "数据不足：轻仓观望，等环境明朗再动"

    # 情绪修正
    emotion_note = ""
    if emotion_score is not None:
        if emotion_score >= 70:
            emotion_note = "情绪高涨，注意兑现节奏，不追最后一棒"
        elif emotion_score <= 35:
            emotion_note = "情绪冰点，恐慌中孕育机会，可低吸错杀"
    elif emotion_phase in ("退潮", "冰点"):
        emotion_note = f"情绪{emotion_phase}，减少操作，控制回撤"

    stock_type_advice = [
        {
            "type": "强势股（创新高/放量突破）",
            "advice": "回调不破 5 日线可持有；放量滞涨或跌破 5 日线减仓；环境弱时首日突破不追",
        },
        {
            "type": "回调股（上升趋势回踩）",
            "advice": "回踩 20 日线企稳、缩量可低吸；跌破 20 日线止损离场",
        },
        {
            "type": "超跌股（RSI 超卖）",
            "advice": "只做快进快出的反弹，反弹到压力位/5 日线减仓，不恋战",
        },
        {
            "type": "题材股（连板/概念）",
            "advice": "跟随情绪周期：升温期持有、退潮期坚决减仓；不接最后一棒",
        },
        {
            "type": "持仓股",
            "advice": "跌破止损价/20日线无条件执行止损；浮盈按移动止盈保护利润；震荡市多做T摊成本",
        },
    ]

    summary = f"市场{_ENV_CN.get(env, env)}（仓位乘数 {multiplier}）：{position_advice}"
    if emotion_note:
        summary += f"；{emotion_note}"

    return {
        "env": env,
        "position_multiplier": multiplier,
        "position_advice": position_advice,
        "emotion_note": emotion_note,
        "stock_type_advice": stock_type_advice,
        "summary": summary,
    }


# ---------------- 持仓操作预判 ----------------

def calc_position_forecast(rows: list[dict]) -> list[dict]:
    """持仓 → 操作预判（纯函数，不连库）。

    rows 每项：symbol/name/buy_price/stop_price/close/ma20/high_since_buy（复用卖出信号字段）
    + 可选 card（get_signal 结果）：signal.score/direction/confidence、trend.resonance.level/label
    + 可选 rsi14（短线超买判断）
    输出按风险级别排序：danger > warn > info > good。
    """
    from app.services.position_signal_service import calc_position_signals

    if not rows:
        return []

    sell_signals = calc_position_signals(rows)
    by_symbol: dict[str, list[dict]] = {}
    for sig in sell_signals:
        by_symbol.setdefault(sig["symbol"], []).append(sig)

    result = []
    for row in rows:
        symbol = row.get("symbol") or ""
        name = row.get("name") or symbol
        close = row.get("close")
        buy_price = row.get("buy_price")
        card = row.get("card") or {}
        signal = card.get("signal") or {}
        resonance = (card.get("trend") or {}).get("resonance") or {}
        level = resonance.get("level", 0)
        trend_label = resonance.get("label", "")
        rsi14 = row.get("rsi14")
        sigs = by_symbol.get(symbol, [])

        danger = [s for s in sigs if s["level"] == "danger"]
        warn = [s for s in sigs if s["level"] == "warn"]
        info = [s for s in sigs if s["level"] == "info"]
        s_score = signal.get("score", 0)
        direction = signal.get("direction", "hold")
        confidence = signal.get("confidence", "")

        # 浮盈状态
        float_pnl_pct = None
        if close is not None and buy_price:
            float_pnl_pct = round((close - buy_price) / buy_price * 100, 1)

        entry = (card.get("levels") or {}).get("entry", [])
        stop = (card.get("levels") or {}).get("stop")

        # 持仓适配周期（短线做T / 波段持有 / 长线持有）
        horizon = judge_horizon(card)

        if danger:
            op = OP_STOP_OUT if any(s["signal_type"] in ("stop_hit", "trend_break", "trailing_stop") for s in danger) else OP_REDUCE
            level_out = LVL_DANGER
            advice = f"触发卖出信号：{'；'.join(s['detail'] for s in danger[:2])}"
            advice += " → 无条件执行止损纪律（少亏优先），反弹也不恋战。"
        elif warn:
            op = OP_REDUCE
            level_out = LVL_WARN
            advice = f"警告：{'；'.join(s['detail'] for s in warn[:2])} → 减仓控制风险，跌破止损价清仓。"
        elif info and any(s["signal_type"] == "near_target" for s in info):
            op = OP_TAKE_PROFIT
            level_out = LVL_INFO
            advice = f"{info[0]['detail']} → 分批止盈锁利，剩余仓位按移动止损保护。"
        elif direction == "sell" or s_score < -30:
            op = OP_REDUCE
            level_out = LVL_WARN
            advice = f"六维信号偏空（{s_score:+.1f}分）→ 减仓避险，不接下跌趋势。"
        elif direction == "buy" and level >= 4 and confidence in ("强", "中"):
            if rsi14 is not None and rsi14 > 70:
                op = OP_T
                level_out = LVL_GOOD
                advice = f"趋势共振 {level} 星向上但短线超买（RSI {rsi14:.0f}）→ 持有底仓，高抛低吸做T降成本；回踩{entry[0] if entry else '支撑'}附近接回。"
            else:
                op = OP_ADD if float_pnl_pct is not None and float_pnl_pct <= 5 else OP_HOLD
                level_out = LVL_GOOD
                advice = f"六维信号偏多（{s_score:+.1f}分）+ 共振 {level} 星（{trend_label}）→ 趋势健康，持有；回踩 {entry[0] if entry else '支撑'} 附近可加仓。"
        elif level >= 4:
            op = OP_SWING
            level_out = LVL_GOOD
            advice = f"多周期共振 {level} 星（{trend_label}）→ 波段持有，沿趋势做；破 {stop or '20日线'} 止盈/止损。"
        else:
            op = OP_HOLD
            level_out = LVL_INFO
            advice = "无明确卖出信号、趋势平淡 → 继续持有观察，设好止损（跌破止损价无条件离场）。"

        result.append(
            {
                "symbol": symbol,
                "name": name,
                "source": row.get("source", ""),
                "close": close,
                "buy_price": buy_price,
                "float_pnl_pct": float_pnl_pct,
                "stop": stop,
                "entry": entry,
                "operation": op,
                "operation_level": level_out,
                "horizon": horizon,
                "signals": [s["label"] for s in sigs],
                "signal_score": s_score,
                "direction": direction,
                "confidence": confidence,
                "trend_label": trend_label,
                "trend_level": level,
                "advice": advice,
            }
        )

    rank = {LVL_DANGER: 0, LVL_WARN: 1, LVL_INFO: 2, LVL_GOOD: 3}
    result.sort(key=lambda x: rank.get(x["operation_level"], 9))
    return result


# ---------------- 交易周期判定（短线/波段中线/长线） ----------------

HORIZON_LABELS = {
    "short": "短线",
    "short_mid": "短线/波段",
    "mid": "波段/中线",
    "mid_long": "中线/长线",
    "long": "长线",
}

HORIZON_ADVICE = {
    "short": "高波动/强动量 → 短线博弈（1-10日）：轻仓快进快出，严格止损（≤5%），不恋战；不做中长线。",
    "short_mid": "动量较强 → 短线为主（1-10日）快进快出；回踩不破关键位可升级为波段持有。",
    "mid": "周线向上、日线趋势确认 → 波段/中线持有（10-60日）：回踩MA20低吸、放量滞涨高抛，破MA20离场。",
    "mid_long": "底部反转+趋势修复 → 中线布局（1-3月）：分批建仓，反弹至压力位减仓；需基本面持续确认。",
    "long": "产业趋势+基本面支撑 → 长线持有（3月以上）：回调分批、逢低布局，波段仓位可做T降成本；破核心逻辑才离场。",
}


def judge_horizon(card: dict | None) -> dict:
    """判定个股当前适配的交易周期（纯函数，可单测）。

    依据（慎重，宁缺毋滥）：
    1. 长线：周线上升 + 月线不弱（上升/震荡）+ 基本面维度为正（财务/估值支撑）
       → 产业趋势+价值逻辑，吃主升
    2. 波段/中线：周线上升（月线不论）+ 日线不弱 → 沿周线趋势做波段
    3. 短线/波段：日线上升 + 周线震荡 → 日线动量为主
    4. 短线：周线下降/弱势 + 日线反弹（超跌/超买）→ 快进快出
    """
    if card is None:
        return {"key": "mid", "label": HORIZON_LABELS["mid"], "advice": HORIZON_ADVICE["mid"]}
    trend = card.get("trend") or {}
    daily = (trend.get("daily") or {}).get("state", "")
    weekly = (trend.get("weekly") or {}).get("state", "")
    monthly = (trend.get("monthly") or {}).get("state", "")
    dims = {(d.get("dim") or ""): d.get("score") for d in ((card.get("signal") or {}).get("dims") or [])}
    fund_ok = (dims.get("fundamental") or 0) > 0

    weekly_up = weekly == "上升"
    monthly_up = monthly == "上升"
    monthly_flat = monthly in ("上升", "震荡", "")
    daily_up = daily == "上升"

    if weekly_up and monthly_up and fund_ok:
        key = "long"
    elif weekly_up and monthly_flat:
        key = "mid"
    elif daily_up and weekly in ("上升", "震荡"):
        key = "short_mid"
    else:
        key = "short"
    return {"key": key, "label": HORIZON_LABELS[key], "advice": HORIZON_ADVICE[key]}


# ---------------- 建仓候选预判（早盘宝/盘尾宝二次分析） ----------------

# 建仓候选回测基准条件（趋势启动逻辑：站上MA20 + MACD金叉 —— 与候选入选逻辑匹配、触发频率适中）
BT_CONDITIONS = ["price_above_ma20", "macd_golden_cross"]
# 回测取数窗口（约 N 个交易日）
BT_DAYS = 400

# 建仓质量分门槛（0-100）：62 建议建仓 / 50 轻仓试探
BUILD_SCORE_BUILD = 62.0
BUILD_SCORE_TRIAL = 50.0


def _backtest_candidate(db, ts_code: str) -> dict | None:
    """对候选跑趋势跟随条件回测（近 250 日），返回胜率/盈亏比/回撤统计；失败返回 None。

    这是"可达标胜率"的核心证据：该股按趋势逻辑历史表现如何。
    """
    from app.services.backtest_service import run_backtest

    try:
        start = (dt.date.today() - dt.timedelta(days=BT_DAYS * 1.6)).isoformat()  # 约 250 交易日
        r = run_backtest(
            ts_code=ts_code,
            conditions=list(BT_CONDITIONS),
            start_date=start,
        )
        if "error" in r or not r.get("stats"):
            return None
        stats = r["stats"]
        return {
            "win_rate": stats.get("win_rate"),
            "trade_count": stats.get("trade_count", 0),
            "profit_factor": stats.get("profit_factor"),
            "max_drawdown": stats.get("max_drawdown"),
            "annualized": stats.get("annualized"),
            "period": stats.get("period", ""),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("候选回测失败 %s: %s", ts_code, exc)
        return None


def _compute_build_score(
    direction: str,
    s_score: float,
    confidence: str,
    level: int,
    ratio: float | None,
    bt: dict | None,
    tech_score: float | None,
    fund_score: float | None,
) -> float:
    """建仓质量分（0-100）：信号 + 共振 + 置信 + 盈亏比 + 历史回测 + 技术/资金双确认。

    权重设计（宁缺毋滥）：
      - 信号方向 15 + 分数 15（信号面 30）
      - 共振 16（趋势确认）
      - 置信 6
      - 历史回测胜率 15（样本≥3 全权重，<3 减半 —— 样本不足不采信）
      - 盈亏比 8（少亏核心：赔率）
      - 技术+资金双正 5
    """
    score = 0.0

    # 信号面
    if direction == "buy":
        score += 15.0
    elif direction == "hold":
        score += 6.0
    score += max(0.0, min(1.0, (float(s_score) + 100) / 200)) * 15.0

    # 趋势共振
    score += max(0, min(5, int(level))) * 3.2

    # 置信度
    score += {"强": 6.0, "中": 3.0}.get(confidence, 0.0)

    # 历史回测胜率（最强证据：样本≥3 才全权重）
    if bt and bt.get("win_rate") is not None:
        n = int(bt.get("trade_count") or 0)
        w = float(bt["win_rate"])
        weight = 1.0 if n >= 3 else 0.5
        score += min(15.0, w * 0.15) * weight

    # 盈亏比（赔率保护）
    if ratio is not None:
        if ratio >= 2.0:
            score += 8.0
        elif ratio >= 1.5:
            score += 5.0
        elif ratio >= 1.0:
            score += 3.0

    # 技术 + 资金 双维度为正（量价资金共振）
    if tech_score is not None and fund_score is not None and tech_score > 0 and fund_score > 0:
        score += 5.0

    return round(score, 1)


def calc_candidate_forecast(
    source: str,
    symbol: str,
    name: str,
    refine_score: float | None,
    suggestion: str,
    card: dict | None,
    env_multiplier: float,
    bt: dict | None = None,
) -> dict:
    """单个候选股票 → 建仓预判（纯函数，融合五维证据：信号/共振/盈亏比/历史回测/维度共振）。

    card：get_signal 卡片（signal/trend/levels）。card 为 None → 观察（数据不足）。
    bt：_backtest_candidate 的历史回测统计（趋势跟随条件）。
    环境乘数：熊市提高建仓门槛，牛市适度放宽。
    """
    base = {"source": source, "symbol": symbol, "name": name, "refine_score": refine_score}

    if card is None:
        return {
            **base,
            "operation": OP_WATCH,
            "operation_level": LVL_INFO,
            "build_position": False,
            "build_score": None,
            "horizon": None,
            "backtest": bt,
            "logic": ["二次分析数据不足，仅作观察"],
            "advice": "信号数据缺失，无法给出建仓预判，先观察。",
        }

    signal = card.get("signal") or {}
    resonance = (card.get("trend") or {}).get("resonance") or {}
    level = resonance.get("level", 0)
    trend_label = resonance.get("label", "")
    s_score = signal.get("score", 0)
    direction = signal.get("direction", "hold")
    confidence = signal.get("confidence", "")
    levels = card.get("levels") or {}
    entry = levels.get("entry", [])
    stop = levels.get("stop")
    ratio = levels.get("ratio")
    targets = levels.get("targets", [])

    # 六维维度得分（技术/资金双确认用）
    dim_scores = {d.get("dim"): d.get("score") for d in (signal.get("dims") or [])}
    tech_score = dim_scores.get("technical")
    fund_score = dim_scores.get("fund")

    # 建仓质量分（五维证据融合）
    build_score = _compute_build_score(
        direction, s_score, confidence, level, ratio, bt, tech_score, fund_score
    )

    # 交易周期标注（短线/波段中线/长线）
    horizon = judge_horizon(card)

    # 信号偏空 → 直接不建议（即使回测好也不逆势）
    if direction == "sell" or s_score < -20:
        return {
            **base,
            "operation": OP_AVOID,
            "operation_level": LVL_DANGER,
            "build_position": False,
            "build_score": build_score,
            "horizon": horizon,
            "backtest": bt,
            "logic": [f"六维信号偏空（{s_score:+.1f}分）", f"方向：{direction}"],
            "advice": "二次分析信号偏空，不建仓；待趋势修复后再评估。",
        }

    # 信号方向权重
    is_buy = direction == "buy"
    strong_trend = level >= 4
    decent_trend = level >= 3
    not_negative = s_score >= 0
    positive = s_score >= 10
    confidence_ok = confidence in ("强", "中")

    # 早盘宝"重点布局"建议加权（其初选已含资金/量能因子）
    focus_pick = source == "早盘宝" and suggestion in ("重点布局", "关注")

    # 回测证据（样本≥3 才采信；样本不足时降低采信）
    bt_ok = bt is not None and (bt.get("trade_count") or 0) >= 3 and (bt.get("win_rate") or 0) >= 45
    bt_bad = bt is not None and (bt.get("trade_count") or 0) >= 3 and (bt.get("win_rate") or 0) < 40

    logic: list[str] = []
    if is_buy:
        logic.append(f"六维信号买入（{s_score:+.1f}分）")
    else:
        logic.append(f"六维信号观望（{s_score:+.1f}分）")
    if strong_trend:
        logic.append(f"趋势强共振 {level} 星（{trend_label}）")
    elif decent_trend:
        logic.append(f"趋势共振 {level} 星（{trend_label}）")
    if confidence_ok:
        logic.append(f"信号置信度：{confidence}")
    if ratio is not None:
        logic.append(f"盈亏比 {ratio}（目标{targets[0] if targets else '--'} / 止损{stop or '--'}）")
    if bt:
        n = bt.get("trade_count") or 0
        if n >= 3:
            logic.append(
                f"历史回测：{bt.get('period', '近一年')} 胜率 {bt.get('win_rate')}%（{n}笔）"
                f"盈亏比 {bt.get('profit_factor')}"
            )
            if bt.get("max_drawdown") is not None:
                logic.append(f"回测最大回撤 {bt.get('max_drawdown')}%")
        elif n > 0:
            logic.append(f"历史回测：近一年仅 {n} 次触发信号，样本不足不作证据")
        else:
            logic.append("历史回测：近一年未触发趋势启动信号，无样本")
    if bt_bad:
        logic.append("⚠ 回测胜率偏低，历史按此逻辑表现差")
    if refine_score is not None and refine_score >= 55:
        logic.append(f"初选深度精选分 {refine_score:.1f}")
    if focus_pick:
        logic.append(f"早盘宝建议：{suggestion}")
    if entry and len(entry) >= 2:
        logic.append(f"参考买入 {entry[0]}~{entry[1]}")
    if stop:
        logic.append(f"止损位 {stop}（跌破离场）")
    if env_multiplier < 1.0:
        logic.append(f"市场{_ENV_CN.get('熊', '熊')}，仓位乘数 {env_multiplier}，建仓门槛提高")

    # ---- 建议建仓（质量分 + 双证据门槛：信号共振 AND 历史回测/赔率）----
    build_ok = build_score >= BUILD_SCORE_BUILD and not bt_bad
    # 双证据放宽：信号强 + 共振强（回测无样本时也允许，但仅限置信强）
    build_fallback = (
        build_score >= BUILD_SCORE_BUILD
        and bt is None
        and is_buy
        and strong_trend
        and confidence == "强"
    )
    if (build_ok or build_fallback) and env_multiplier >= 0.5:
        return {
            **base,
            "operation": OP_BUILD,
            "operation_level": LVL_BUILD,
            "build_position": True,
            "build_score": build_score,
            "horizon": horizon,
            "backtest": bt,
            "logic": logic,
            "advice": "⭐建议建仓：信号/共振/盈亏比/历史回测 多维证据达标，符合建仓条件；按参考买入区间分批建仓，跌破止损位无条件离场。",
            "entry": entry,
            "stop": stop,
        }

    # ---- 轻仓试探（质量分中位，或弱共振但趋势不空；回测差直接排除）----
    trial_ok = not bt_bad and (
        (build_score >= BUILD_SCORE_TRIAL and env_multiplier >= 1.0)
        or (is_buy and not_negative and env_multiplier >= 1.0)
        or (decent_trend and not_negative and confidence_ok and env_multiplier >= 1.0)
        or (strong_trend and not_negative and confidence_ok)
        or (focus_pick and decent_trend and not_negative and env_multiplier >= 1.0)
    )
    if trial_ok:
        return {
            **base,
            "operation": OP_TRIAL,
            "operation_level": LVL_WARN,
            "build_position": False,
            "build_score": build_score,
            "horizon": horizon,
            "backtest": bt,
            "logic": logic,
            "advice": "证据未达强建仓标准 → 轻仓试探（1-2成），回踩参考买入区可分批，确认后再加。",
            "entry": entry,
            "stop": stop,
        }

    # ---- 回测证据否定（历史按此逻辑胜率过低）→ 不操作 ----
    if bt_bad:
        return {
            **base,
            "operation": OP_WATCH,
            "operation_level": LVL_INFO,
            "build_position": False,
            "build_score": build_score,
            "horizon": horizon,
            "backtest": bt,
            "logic": logic,
            "advice": f"⚠ 历史回测按此逻辑胜率过低（{bt.get('win_rate')}%，{bt.get('trade_count')}笔）→ 该股不适合当前建仓逻辑，不参与。",
            "entry": entry,
            "stop": stop,
        }

    # ---- 等待回调（信号偏多但防守环境/证据不足）----
    if is_buy:
        return {
            **base,
            "operation": OP_WAIT,
            "operation_level": LVL_INFO,
            "build_position": False,
            "build_score": build_score,
            "horizon": horizon,
            "backtest": bt,
            "logic": logic,
            "advice": "信号偏多但当前为防守环境（熊/弱市）或证据不足 → 等待市场企稳、回调到参考买入区再介入。",
            "entry": entry,
            "stop": stop,
        }

    return {
        **base,
        "operation": OP_WATCH,
        "operation_level": LVL_INFO,
        "build_position": False,
        "build_score": build_score,
        "horizon": horizon,
        "backtest": bt,
        "logic": logic,
        "advice": "信号平淡（无明确买入共振）→ 观察，跟踪{trend_label or '趋势'}变化，出现买入信号再评估。",
        "entry": entry,
        "stop": stop,
    }


# ---------------- 组装（连库） ----------------

def build_forecast(date: str = "") -> dict:
    """组装完整操作预判：大盘指引 + 持仓 + 建仓候选（全部 try/except 容错）。

    复盘语义：仅收盘后（工作日 15:00 起）生成完整复盘数据；盘中返回 is_ready=false
    （持仓/候选用当日锁定与盘中数据不完整，避免误导）。

    date 参数：传入历史交易日时视为"已收盘"（历史日期必然已收盘），允许补生成
    历史复盘的操作预判（用于服务掉线后的补跑）。
    """
    from app.utils.trade_calendar import is_trade_day

    now = dt.datetime.now()
    today = dt.date.today().isoformat()
    if date and date != today:
        # 历史日期：已收盘，直接生成（不检查当前时间）
        pass
    elif not (is_trade_day(today) and now.time() >= dt.time(15, 0)):
        reason = "非交易日" if not is_trade_day(today) else "尚未收盘"
        logger.info("操作预判：%s 非复盘时段（%s），返回未就绪", today, reason)
        return {
            "is_ready": False,
            "reason": reason,
            "available_time": "15:00",
            "generated_at": now.isoformat(timespec="seconds"),
            "market_guide": {"env": "", "position_multiplier": 0.8, "position_advice": "", "emotion_note": "", "stock_type_advice": [], "summary": ""},
            "positions": [],
            "candidates": [],
        }

    db = SessionLocal()
    try:
        # 1. 大盘指引
        guide = {"env": "unknown", "position_multiplier": 0.8, "position_advice": "", "emotion_note": "", "stock_type_advice": [], "summary": ""}
        try:
            from app.services.market_environment_service import get_market_environment

            env_data = get_market_environment()
            env = env_data.get("env", "unknown")
            mult = float(env_data.get("position_multiplier", 0.8))
            emotion_score = None
            emotion_phase = ""
            try:
                emo = db.execute(
                    select(EmotionDaily).order_by(EmotionDaily.trade_date.desc()).limit(1)
                ).scalar_one_or_none()
                if emo is not None:
                    emotion_score = getattr(emo, "score", None)
                    emotion_phase = getattr(emo, "emotion_phase", "") or ""
            except Exception:  # noqa: BLE001
                pass
            guide = judge_market_guide(env, mult, emotion_score, emotion_phase)
        except Exception as exc:  # noqa: BLE001
            logger.warning("大盘指引失败: %s", exc)

        # 2. 持仓预判
        positions = _forecast_positions(db)

        # 3. 建仓候选（早盘宝 + 盘尾宝指定日期锁定结果）
        candidates = _forecast_candidates(db, float(guide.get("position_multiplier", 1.0)), date)

        return {
            "is_ready": True,
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "market_guide": guide,
            "positions": positions,
            "candidates": candidates,
        }
    finally:
        db.close()


def _latest_indicator_rsi(db, ts_code: str) -> float | None:
    """最新 RSI14（短线超买判断）。"""
    try:
        row = (
            db.execute(
                select(IndicatorDaily.rsi14)
                .where(IndicatorDaily.ts_code == ts_code)
                .order_by(IndicatorDaily.trade_date.desc())
                .limit(1)
            )
            .scalar_one_or_none()
        )
        return row if isinstance(row, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


def _forecast_positions(db) -> list[dict]:
    """持仓 → 操作预判（真实持仓 + 模拟盘，复用卖出信号组装 + 六维卡片 + RSI）。"""
    from app.services.signal_service import get_signal

    try:
        positions = db.query(SimPosition).filter(SimPosition.status == "open").all()
        rows = []
        for pos in positions:
            try:
                from app.models.kline import KlineDaily

                krows = (
                    db.query(KlineDaily)
                    .filter(KlineDaily.ts_code == pos.ts_code)
                    .order_by(KlineDaily.trade_date.desc())
                    .limit(40)
                    .all()
                )
                closes = [k.close for k in krows if k.close is not None]
                if not closes:
                    continue
                ma20 = sum(closes[:20]) / len(closes[:20])
                card = get_signal(pos.ts_code)
                rsi14 = _latest_indicator_rsi(db, pos.ts_code)
                rows.append(
                    {
                        "symbol": pos.symbol,
                        "name": pos.name,
                        "buy_price": pos.buy_price,
                        "stop_price": pos.stop_price,
                        "close": closes[0],
                        "ma20": ma20,
                        "high_since_buy": max(closes),
                        "card": card,
                        "rsi14": rsi14,
                        "source": "模拟盘",
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("持仓预判 %s 失败: %s", getattr(pos, "symbol", "?"), exc)
                continue
        # 真实持仓（手动录入，加权成本）
        try:
            from app.models.kline import KlineDaily
            from app.models.real_position import RealPosition

            real_positions = db.query(RealPosition).filter(RealPosition.status == "open").all()
            for pos in real_positions:
                try:
                    krows = (
                        db.query(KlineDaily)
                        .filter(KlineDaily.ts_code == pos.ts_code)
                        .order_by(KlineDaily.trade_date.desc())
                        .limit(40)
                        .all()
                    )
                    closes = [k.close for k in krows if k.close is not None]
                    if not closes:
                        continue
                    ma20 = sum(closes[:20]) / len(closes[:20])
                    card = get_signal(pos.ts_code)
                    rsi14 = _latest_indicator_rsi(db, pos.ts_code)
                    rows.append(
                        {
                            "symbol": pos.symbol,
                            "name": pos.name,
                            "buy_price": pos.avg_cost,
                            "stop_price": pos.stop_price,
                            "close": closes[0],
                            "ma20": ma20,
                            "high_since_buy": max(closes),
                            "card": card,
                            "rsi14": rsi14,
                            "source": "真实持仓",
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("真实持仓预判 %s 失败: %s", getattr(pos, "symbol", "?"), exc)
                    continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("真实持仓读取失败: %s", exc)
        return calc_position_forecast(rows)
    except Exception as exc:  # noqa: BLE001
        logger.warning("持仓预判失败: %s", exc)
        return []


def _load_locked_file(today: str, name: str):
    """读当日锁定结果文件（morning/tail），无则 None。

    盘前宝/尾盘宝当天结果已锁定落盘（data/morning|tail/{name}_{date}.json），
    复盘/推送的建仓候选**优先用锁定结果**（与盘前/尾盘宝完全一致，不受表写入影响）。
    """
    import json

    from app.core.config import DATA_DIR

    p = DATA_DIR / name / f"{name}_{today}.json"
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:  # noqa: BLE001
        return None
    return None


def _forecast_candidates(db, env_multiplier: float, date: str = "") -> list[dict]:
    """早盘宝 + 盘尾宝 入选 → 建仓预判（二次分析）。

    数据源优先级（确保与锁定结果一致、复盘准确）：
    1. 指定日期锁定文件（data/morning|tail/{name}_{date}.json）——盘前/尾盘宝锁定结果
    2. 回退：数据库表最新一日记录（历史/当天未生成时）
    """
    import datetime as dt_now

    from app.services.signal_service import get_signal
    from app.services.stock_service import resolve_ts_code

    today = date or dt_now.date.today().isoformat()
    results: list[dict] = []
    seen: set[str] = set()

    # ---- 早盘宝（盘前宝）候选 ----
    try:
        locked = _load_locked_file(today, "morning")
        picks: list[dict] = []
        data_date = today
        if locked and locked.get("results"):
            for it in locked["results"][:8]:
                sym = it.get("symbol")
                if not sym:
                    continue
                ts = it.get("ts_code") or resolve_ts_code(sym)
                picks.append(
                    {
                        "ts_code": ts or f"{sym}.SZ",
                        "symbol": sym,
                        "name": it.get("name", ""),
                        "refine_score": it.get("refine_score") or it.get("score"),
                        "suggestion": it.get("suggestion", "") or "",
                    }
                )
        else:
            # 回退表（最新一日），并标注数据日期
            last_date = db.execute(select(MorningPick.pick_date).order_by(MorningPick.pick_date.desc()).limit(1)).scalar_one_or_none()
            if last_date:
                data_date = last_date
                for p in (
                    db.query(MorningPick)
                    .filter(MorningPick.pick_date == last_date)
                    .order_by(MorningPick.refine_score.desc())
                    .all()
                )[:8]:
                    picks.append(
                        {
                            "ts_code": p.ts_code,
                            "symbol": p.symbol,
                            "name": p.name,
                            "refine_score": p.refine_score,
                            "suggestion": p.suggestion or "",
                        }
                    )
        for p in picks:
            if p["ts_code"] in seen:
                continue
            seen.add(p["ts_code"])
            card = None
            try:
                card = get_signal(p["ts_code"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("建仓候选信号 %s 失败: %s", p["ts_code"], exc)
            bt = None
            if card:
                sig = card.get("signal") or {}
                if sig.get("direction") != "sell" and (sig.get("score") or 0) >= -20:
                    bt = _backtest_candidate(db, p["ts_code"])
            results.append(
                {
                    **calc_candidate_forecast(
                        "早盘宝", p["symbol"], p["name"], p["refine_score"],
                        p["suggestion"], card, env_multiplier, bt,
                    ),
                    "data_date": data_date,
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝建仓候选失败: %s", exc)

    # ---- 盘尾宝候选 ----
    try:
        locked = _load_locked_file(today, "tail")
        picks: list[dict] = []
        data_date = today
        if locked and locked.get("results"):
            for it in locked["results"][:8]:
                sym = it.get("symbol")
                if not sym:
                    continue
                picks.append(
                    {
                        "ts_code": it.get("ts_code") or resolve_ts_code(sym) or f"{sym}.SZ",
                        "symbol": sym,
                        "name": it.get("name", ""),
                        "refine_score": it.get("composite_score") or it.get("score"),
                    }
                )
        else:
            last_date = db.execute(select(TailPick.pick_date).order_by(TailPick.pick_date.desc()).limit(1)).scalar_one_or_none()
            if last_date:
                data_date = last_date
                for p in (
                    db.query(TailPick)
                    .filter(TailPick.pick_date == last_date)
                    .order_by(TailPick.score.desc())
                    .all()
                )[:8]:
                    picks.append(
                        {
                            "ts_code": p.ts_code,
                            "symbol": p.symbol,
                            "name": p.name,
                            "refine_score": p.score,
                        }
                    )
        for p in picks:
            if p["ts_code"] in seen:
                continue
            seen.add(p["ts_code"])
            card = None
            try:
                card = get_signal(p["ts_code"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("建仓候选信号 %s 失败: %s", p["ts_code"], exc)
            bt = None
            if card:
                sig = card.get("signal") or {}
                if sig.get("direction") != "sell" and (sig.get("score") or 0) >= -20:
                    bt = _backtest_candidate(db, p["ts_code"])
            results.append(
                {
                    **calc_candidate_forecast(
                        "盘尾宝", p["symbol"], p["name"], p["refine_score"],
                        "", card, env_multiplier, bt,
                    ),
                    "data_date": data_date,
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝建仓候选失败: %s", exc)

    # 排序：建议建仓 > 轻仓试探 > 等待回调 > 观察 > 不建议；同档按建仓质量分（数据化）
    order = {OP_BUILD: 0, OP_TRIAL: 1, OP_WAIT: 2, OP_WATCH: 3, OP_AVOID: 4}
    # 过滤"观察/不建议"：达不到参与门槛的不展示（宁缺毋滥，空则前端显示"无可候选建仓股票"）
    results = [r for r in results if r.get("operation") not in (OP_WATCH, OP_AVOID)]
    results.sort(
        key=lambda x: (
            order.get(x.get("operation", OP_WATCH), 5),
            -(x.get("build_score") if x.get("build_score") is not None else -1),
            -(x.get("refine_score") or 0),
        )
    )

    # 补充行业（新浪行业 StockBoard）与市场板块（按代码前缀），供按行业/板块分类
    try:
        from app.models.board import StockBoard

        symbols = [r.get("symbol", "") for r in results if r.get("symbol")]
        board_map: dict[str, str] = {}
        if symbols:
            for row in db.execute(select(StockBoard).where(StockBoard.symbol.in_(symbols))).scalars().all():
                board_map[row.symbol] = row.board
        for r in results:
            sym = r.get("symbol", "")
            r["board"] = board_map.get(sym, "")
            r["market"] = _market_board(sym)
    except Exception as exc:  # noqa: BLE001
        logger.warning("候选行业/板块补充失败: %s", exc)
        for r in results:
            r.setdefault("board", "")
            r.setdefault("market", _market_board(r.get("symbol", "")))
    return results


def _market_board(symbol: str) -> str:
    """按代码前缀识别市场板块。"""
    if symbol.startswith("68"):
        return "科创板"
    if symbol.startswith("30"):
        return "创业板"
    if symbol.startswith(("8", "4", "92")):
        return "北交所"
    return "主板"
