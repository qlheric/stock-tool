"""市场环境状态机：基于上证指数 20 日线方向 + 量能变化，持续判定牛/熊/震荡。

用途：作为仓位建议的环境乘数（position_multiplier）与决策摘要的环境输入。

判定依据（顺序）：
1. 数据不足（len<25 或收盘价有 None）→ unknown，乘数 0.8
2. 收盘价站上 20 日线且 20 日线明显向上（斜率 > +0.5%）→ 牛，乘数 1.2
3. 收盘价跌破 20 日线且 20 日线明显向下（斜率 < -0.5%）→ 熊，乘数 0.5
4. 其余 → 震荡，乘数 1.0
"""


def judge_environment(closes: list[float], amounts: list[float] | None = None) -> dict:
    """纯函数：根据指数收盘价序列（按时间升序）判定当前市场环境。

    参数：
        closes: 按时间升序的指数收盘价序列，至少 25 个。
        amounts: 按时间升序的成交额序列（与 closes 对齐），可为 None。

    返回（7 个键）：
        env / close / ma20 / ma20_slope_pct / volume_trend / reason / position_multiplier
    """
    # 1. 数据不足：少于 25 个，或收盘价存在空值 → unknown
    if len(closes) < 25 or any(c is None for c in closes):
        close = float(closes[-1]) if closes and closes[-1] is not None else None
        ma20 = None
        if len(closes) >= 20 and all(c is not None for c in closes[-20:]):
            ma20 = round(sum(closes[-20:]) / 20, 2)
        return {
            "env": "unknown",
            "close": close,
            "ma20": ma20,
            "ma20_slope_pct": 0.0,
            "volume_trend": None,
            "reason": "数据不足，无法判定市场环境",
            "position_multiplier": 0.8,
            "realized_vol": None,
        }

    close_raw = float(closes[-1])
    # 最新 20 日线（最近 20 个收盘价均值）
    ma20_now = sum(closes[-20:]) / 20

    # 20 日线近 10 日斜率：10 个交易日前那一天的 20 日线，需至少 30 个点
    if len(closes) >= 30:
        ma20_10ago = sum(closes[-30:-10]) / 20
        slope_raw = (ma20_now - ma20_10ago) / ma20_10ago * 100 if ma20_10ago else 0.0
    else:
        slope_raw = 0.0  # 点数不足以计算 10 日前的 20 日线，斜率按 0 保守处理
    ma20_slope_pct = round(slope_raw, 2)

    ma20 = round(ma20_now, 2)
    close = round(close_raw, 2)

    # 20 日已实现波动率（日收益率总体标准差 %，D8③ 波动率目标仓位用：
    # 波动大 → 仓位自动收敛，落实"亏钱轻仓"；Moreira & Muir 2017 波动率目标）
    realized_vol = None
    if len(closes) >= 21:
        import statistics

        rets = [
            (closes[i] / closes[i - 1] - 1) * 100
            for i in range(len(closes) - 20, len(closes))
        ]
        realized_vol = round(statistics.pstdev(rets), 2)

    # 量能趋势：近 5 日均量 / 近 20 日均量（amounts 缺失或有空值则 None）
    volume_trend = None
    if amounts is not None and len(amounts) >= 20 and all(a is not None for a in amounts[-20:]):
        avg5 = sum(amounts[-5:]) / 5
        avg20 = sum(amounts[-20:]) / 20
        volume_trend = round(avg5 / avg20, 2) if avg20 else None

    # 2. 牛：收盘价站上 20 日线且 20 日线明显向上
    if close_raw > ma20_now and slope_raw > 0.5:
        env, multiplier = "牛", 1.2
        reason = f"收盘价高于20日线且20日线向上（斜率{ma20_slope_pct:+}%）"
    # 3. 熊：收盘价跌破 20 日线且 20 日线明显向下
    elif close_raw < ma20_now and slope_raw < -0.5:
        env, multiplier = "熊", 0.5
        reason = f"收盘价低于20日线且20日线向下（斜率{ma20_slope_pct:+}%）"
    # 4. 其余 → 震荡
    else:
        env, multiplier = "震荡", 1.0
        reason = f"收盘价在20日线附近震荡整理（斜率{ma20_slope_pct:+}%）"

    if volume_trend is not None:
        reason += f"，量能 {volume_trend}x"

    return {
        "env": env,
        "close": close,
        "ma20": ma20,
        "ma20_slope_pct": ma20_slope_pct,
        "volume_trend": volume_trend,
        "reason": reason,
        "position_multiplier": multiplier,
        "realized_vol": realized_vol,
    }


def get_market_environment(days: int = 60) -> dict:
    """查询上证指数近 days 条日线（新浪实时接口，指数不落库），返回当前市场环境判定。

    返回：{"trade_date": 最新交易日, **judge_environment 判定结果}；
    无数据或查询异常时不抛异常，返回 {"trade_date": None, **unknown 结果}。
    """
    from app.core.logging import get_logger
    from app.services.index_service import get_index_kline

    logger = get_logger("market_environment_service", "calc")

    try:
        data = get_index_kline("000001", days=days, period="daily")
    except Exception as exc:  # noqa: BLE001
        logger.error("获取上证指数 K 线失败：%s", exc, exc_info=True)
        return {"trade_date": None, **judge_environment([], None)}

    klines = (data or {}).get("klines") or []
    if not klines:
        return {"trade_date": None, **judge_environment([], None)}

    closes: list[float] = []
    amounts: list[float | None] = []
    for k in klines:
        if k.get("close") is None:
            continue
        closes.append(float(k["close"]))
        amounts.append(float(k["vol"]) * 100 if k.get("vol") is not None else None)

    result = judge_environment(closes, amounts)
    base = {"trade_date": klines[-1]["trade_date"], **result}
    # 早盘宝竞价子环境（2026-08-28 D6 ⑭）：早盘宝服务总策略——把当日集合竞价动向/当天趋势研判
    # 接入总策略环境，供 终极策略/复盘/决策摘要 联动参考（竞价子环境 key 如 bull/bear/flat）。
    try:
        import datetime as _dt
        import json as _json
        from pathlib import Path

        from app.core.config import DATA_DIR

        today = _dt.date.today().isoformat()
        p = Path(DATA_DIR) / "morning" / f"morning_{today}.json"
        if p.exists():
            m = _json.loads(p.read_text(encoding="utf-8"))
            trend = m.get("auction_trend") or {}
            sig = m.get("auction_signal") or {}
            base["auction"] = {
                "key": trend.get("key", "unknown"),
                "label": trend.get("label", "未知"),
                "advice": trend.get("advice", ""),
                "confidence": trend.get("confidence", "低"),
                "ups": sig.get("ups"), "downs": sig.get("downs"), "flats": sig.get("flats"),
                "big_up": sig.get("big_up"), "big_down": sig.get("big_down"),
                "limit_up": sig.get("limit_up"), "limit_down": sig.get("limit_down"),
                "avg_volume_ratio": sig.get("avg_volume_ratio"),
                "main_net_inflow_total": sig.get("main_net_inflow_total"),
            }
    except Exception:  # noqa: BLE001
        pass
    return base
