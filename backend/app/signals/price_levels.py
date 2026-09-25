"""参考价位计算：支撑/压力/买入/止损/目标（技术方案 5.4）。

支撑 = max(近20日最低, BOLL下轨, MA20/MA60, 斐波那契0.382回撤)
压力 = min(近20日最高, BOLL上轨, 斐波那契0.618回撤)
买入参考 = max(支撑, close) 附近区间
止损 = 买入参考 - 2×ATR(14)
目标1 = 压力位；目标2 = 压力位 + (压力位-支撑位)×0.5
"""
from __future__ import annotations


def calc_price_levels(klines: list, indicator: dict, horizon: str = "mid") -> dict:
    """计算参考价位。klines: 日K列表（升序），indicator: 最新指标行。

    horizon: 持仓周期（short/short_mid/mid/mid_long/long），决定止损 ATR 倍数分档
    （D8④，2026-08-30 投资理论落地：短线 1.5×/波段 2×/长线 3×，止损宽度匹配周期，
    避免正常波动洗损）；20 日波动率 >5% 时自动放宽一档（波动异常放大时不被洗出）。
    """
    import statistics

    if len(klines) < 25:
        return {"entry": [], "stop": None, "targets": [], "support": None, "resistance": None, "ratio": None, "atr_mult": None}

    closes = [k.close for k in klines if k.close is not None]
    highs = [k.high for k in klines if k.high is not None]
    lows = [k.low for k in klines if k.low is not None]
    if not closes:
        return {"entry": [], "stop": None, "targets": [], "support": None, "resistance": None, "ratio": None}

    close = closes[-1]
    recent_low = min(lows[-20:]) if len(lows) >= 20 else min(lows)
    recent_high = max(highs[-20:]) if len(highs) >= 20 else max(highs)

    # 斐波那契回撤（近60日高低点）
    hi60 = max(highs[-60:]) if len(highs) >= 60 else recent_high
    lo60 = min(lows[-60:]) if len(lows) >= 60 else recent_low
    range60 = hi60 - lo60
    fib_382 = hi60 - range60 * 0.382 if range60 > 0 else close
    fib_618 = hi60 - range60 * 0.618 if range60 > 0 else close

    candidates_support = [recent_low, fib_382]
    candidates_resistance = [recent_high, fib_618]
    if indicator:
        if indicator.boll_lower:
            candidates_support.append(indicator.boll_lower)
        if indicator.boll_upper:
            candidates_resistance.append(indicator.boll_upper)
        if indicator.ma20:
            candidates_support.append(indicator.ma20)
        if indicator.ma60:
            candidates_support.append(indicator.ma60)

    support = max(c for c in candidates_support if c and c < close * 1.05) if any(
        c and c < close * 1.05 for c in candidates_support
    ) else recent_low
    resistance = min(c for c in candidates_resistance if c and c > close * 0.95) if any(
        c and c > close * 0.95 for c in candidates_resistance
    ) else recent_high

    # 买入参考：支撑与收盘价之间（确保 lo <= hi）
    entry_lo = min(close, support) if support and support > close * 0.99 else close * 0.98
    entry_hi = close * 1.01
    if entry_lo > entry_hi:
        entry_lo, entry_hi = entry_hi, entry_lo
    entry = [round(entry_lo, 2), round(entry_hi, 2)]

    # 止损：买入下沿 - N×ATR（N 按周期分档；20日波动>5% 自动放宽一档，防正常波动洗损）
    atr = indicator.atr if indicator and indicator.atr else (recent_high - recent_low) * 0.05
    atr_mult = {"short": 1.5, "short_mid": 2.0, "mid": 2.0, "mid_long": 2.5, "long": 3.0}.get(horizon, 2.0)
    if len(closes) >= 21:
        # 20 日波动率：日收益一律经 `forward_return.day_ratio`（派单 20260925-1746 §二）：
        # 原 `closes[i]/closes[i-1]-1` 是**跨除权日端点比值** ⇒ 除权日会造出一个 -30% 级
        # 假收益，把 vol20 直接顶过 5.0 ⇒ `atr_mult` 被**无端放宽一档**（止损变宽）。
        # 窗口与原式同一段数：`klines[-20:]` 的 20 条日收益 ≡ 原 `range(len-20, len)`。
        # 延迟导入：`app.signals` 层不依赖 `app.services`（照 `import statistics` 既有风格，避免环）。
        from app.services.forward_return import day_ratio

        _kv = [k for k in klines if k.close is not None]
        _rets = [r for r in (day_ratio(k) for k in _kv[-20:]) if r is not None]
        if len(_rets) >= 2:
            vol20 = statistics.pstdev([r * 100.0 for r in _rets])
            if vol20 > 5.0:
                atr_mult = min(atr_mult + 0.5, 3.5)  # 高波动放宽一档，上限 3.5×
    stop = round(entry_lo - atr_mult * atr, 2)

    # 目标：确保高于买入上沿
    t1 = round(resistance, 2)
    t2 = round(resistance + (resistance - support) * 0.5, 2)
    if t1 <= entry_hi:
        t1 = round(entry_hi * 1.03, 2)
        t2 = round(entry_hi * 1.06, 2)
    targets = [t1, t2]

    # 盈亏比
    risk = entry_lo - stop
    reward = t1 - entry_lo
    ratio = round(reward / risk, 2) if risk > 0 and reward > 0 else None

    return {
        "entry": entry,
        "stop": stop,
        "targets": targets,
        "support": round(support, 2),
        "resistance": round(resistance, 2),
        "ratio": ratio,
        "atr_mult": atr_mult,
    }
