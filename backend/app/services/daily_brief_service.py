"""每日决策摘要：一站式"今日结论"（环境 + 情绪 + 仓位建议 + 关注方向 + 风险）。

聚合各服务输出，全部 try/except 容错——任一数据源失败置 None 不影响整体，
适合主页顶部实时展示。仓位建议 = 情绪阶段基准仓位 × 市场环境乘数。
"""
from app.core.logging import get_logger
from app.models.emotion import EmotionDaily
from app.core.database import SessionLocal

logger = get_logger("daily_brief", "calc")


def _today() -> str:
    import datetime as _dt
    return _dt.date.today().isoformat()

# 情绪阶段 → 基准仓位 %
PHASE_BASE = {"冰点": 0, "退潮": 20, "震荡": 35, "回暖": 50, "高潮": 65}
# 环境 → 乘数
ENV_MULT = {"牛": 1.2, "震荡": 1.0, "熊": 0.5, "unknown": 0.8}


def suggest_position(emotion_phase: str, env: str) -> dict:
    """基准仓位 × 环境乘数，钳制 0-80%。"""
    base = PHASE_BASE.get(emotion_phase, 35)
    mult = ENV_MULT.get(env, 1.0)
    pct = max(0, min(80, round(base * mult)))
    if pct == 0:
        sug = "空仓观望"
    elif pct < 20:
        sug = "轻仓试探"
    elif pct < 40:
        sug = "中等仓位"
    elif pct < 60:
        sug = "较重仓位"
    else:
        sug = "重仓进攻"
    return {"position_pct": pct, "suggestion": sug}


def get_daily_brief() -> dict:
    """今日决策摘要。"""
    brief: dict = {
        "trade_date": "",
        "data_date": "",      # 数据日期（最近交易日；非交易日时与 trade_date 相同但明确标注）
        "is_trade_day": True, # 今天是否交易日
        "market_phase": "closed",  # 时段：pre_open 盘前 / trading 盘中 / after_close 已收盘 / closed 休市（9-07 修：盘前标注不随开盘消失）
        "environment": None,
        "emotion": None,
        "money_effect": None,
        "temperature": None,
        "position": None,
        "directions": [],
        "risks": [],
        "conclusion": "",
    }
    try:
        from app.utils.trade_calendar import is_trade_day

        brief["is_trade_day"] = is_trade_day()
    except Exception:  # noqa: BLE001
        pass
    # 时段判定（9-07 修：前端"盘前"标注需随开盘切换；盘中用交易日历+时间，不依赖数据落库）
    try:
        import datetime as _dt

        if brief["is_trade_day"]:
            _now = _dt.datetime.now().time()
            if _now < _dt.time(9, 15):
                brief["market_phase"] = "pre_open"
            elif _now < _dt.time(15, 0):
                brief["market_phase"] = "trading"
            else:
                brief["market_phase"] = "after_close"
    except Exception:  # noqa: BLE001
        pass
    risks: list[str] = []

    # 情绪（取最新落库，不实时重算；若落库日 < 最新交易日，标注数据日期防跨日误读）
    try:
        db = SessionLocal()
        try:
            row = db.query(EmotionDaily).order_by(EmotionDaily.trade_date.desc()).first()
            if row:
                # 最新 K 线交易日（判断情绪是否滞后）
                from sqlalchemy import select

                from app.models.kline import KlineDaily

                latest_k = db.execute(
                    select(KlineDaily.trade_date).order_by(KlineDaily.trade_date.desc()).limit(1)
                ).scalar_one_or_none()
                stale = latest_k is not None and row.trade_date < latest_k
                brief["emotion"] = {
                    "trade_date": row.trade_date, "score": row.emotion_score,
                    "phase": row.emotion_phase, "prev_limit_up_avg_pct": row.prev_limit_up_avg_pct,
                    "stale": stale,  # 情绪数据是否滞后于最新交易日
                }
                # 9-07 修：trade_date=今日结论归属（交易日恒为今天）；data_date=情绪数据实际日期（盘前/盘中=上一交易日收盘数据）
                if brief["is_trade_day"]:
                    brief["trade_date"] = str(_today())
                    brief["data_date"] = row.trade_date
                else:
                    brief["trade_date"] = row.trade_date
                    brief["data_date"] = row.trade_date  # 非交易日沿用
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-情绪失败: %s", exc)

    # 市场环境（B13）
    try:
        from app.services.market_environment_service import get_market_environment
        brief["environment"] = get_market_environment()
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-环境失败: %s", exc)

    # 赚钱效应趋势（B14）
    try:
        from app.services.money_effect_service import get_money_effect_trend
        brief["money_effect"] = get_money_effect_trend(days=10)
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-赚钱效应失败: %s", exc)

    # 市场温度/涨跌
    try:
        from app.services.market_service import get_overview
        ov = get_overview(use_cache=True)
        if ov and not ov.get("error"):
            brief["temperature"] = {
                "score": (ov.get("temperature") or {}).get("score"),
                "level": (ov.get("temperature") or {}).get("level"),
                "up": (ov.get("breadth") or {}).get("up"),
                "down": (ov.get("breadth") or {}).get("down"),
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-温度失败: %s", exc)

    # 关注方向：概念热度前3
    try:
        from app.services.market_struct_service import get_concepts
        concepts = get_concepts()
        brief["directions"] = [h["concept_name"] for h in (concepts.get("heat_top") or [])[:3]]
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-方向失败: %s", exc)

    # 风险：日内熔断 / 回撤 / 环境熊 / 赚钱效应降温
    try:
        from app.services.risk_service import get_intraday_status, get_drawdown
        st = get_intraday_status()
        if st.get("frozen"):
            risks.append("日内已熔断：停止开新仓")
        dd = get_drawdown(limit=5)
        if dd.get("status", {}).get("drawdown_warn"):
            risks.append("累计回撤超阈值：强制降仓")
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-风险失败: %s", exc)
    if brief["environment"] and brief["environment"].get("env") == "熊":
        risks.append("市场环境偏弱：轻仓/空仓优先")
    me = brief["money_effect"] or {}
    if me.get("label") == "赚钱效应降温":
        risks.append("赚钱效应降温：追高风险大")

    # 仓位建议
    phase = (brief["emotion"] or {}).get("phase", "震荡")
    env = (brief["environment"] or {}).get("env", "unknown")
    brief["position"] = suggest_position(phase, env)
    brief["risks"] = risks

    # 结论一句话（更丰富：情绪 + 环境 + 仓位 + 赚钱效应 + 方向 + 风险 + 关键联动）
    emo = brief["emotion"] or {}
    stale_note = f"（{emo.get('trade_date', '')}落库）" if emo.get("stale") else ""
    parts = [f"情绪{phase}{stale_note}（{emo.get('score', '—')}分）"]
    if brief["environment"]:
        parts.append(f"环境{brief['environment'].get('env', '—')}")
    parts.append(f"建议仓位{brief['position']['position_pct']}%（{brief['position']['suggestion']}）")
    me = brief["money_effect"] or {}
    if me.get("label"):
        me_label = str(me.get("label"))
        parts.append(f"赚钱效应{me_label}" if not me_label.startswith("赚钱效应") else me_label)
    if brief["temperature"] and brief["temperature"].get("score") is not None:
        parts.append(f"温度{brief['temperature']['score']}（{brief['temperature'].get('level', '')}）")
    if brief["directions"]:
        parts.append(f"关注方向：{'、'.join(brief['directions'])}")
    # 关键联动：今日信号/明日关注条数（只读落库记录，不重跑全量选股——brief 需秒回）
    try:
        from app.models.watch_pick import WatchPick

        db = SessionLocal()
        try:
            watch_n = db.query(WatchPick).filter(WatchPick.watch_date == brief["trade_date"]).count()
        finally:
            db.close()
        brief["linkage"] = {"signals": 0, "tomorrow_watch": watch_n}
        if watch_n:
            parts.append(f"明日关注 {watch_n} 只")
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策摘要-联动失败: %s", exc)
    if risks:
        parts.append("⚠ " + "；".join(risks))
    brief["conclusion"] = " · ".join(parts)
    return brief
