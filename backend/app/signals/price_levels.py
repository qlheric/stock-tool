"""参考价位计算：支撑/压力/买入/止损/目标（技术方案 5.4）。

支撑 = max(近20日最低, BOLL下轨, MA20/MA60, 斐波那契0.382回撤)
压力 = min(近20日最高, BOLL上轨, 斐波那契0.618回撤)
买入参考 = max(支撑, close) 附近区间
止损 = 买入参考 - 2×ATR(14)
目标1 = 压力位；目标2 = 压力位 + (压力位-支撑位)×0.5
"""
from __future__ import annotations


def calc_price_levels(klines: list, indicator: dict) -> dict:
    """计算参考价位。klines: 日K列表（升序），indicator: 最新指标行。"""
    if len(klines) < 25:
        return {"entry": [], "stop": None, "targets": [], "support": None, "resistance": None, "ratio": None}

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

    # 止损：买入下沿 - 2×ATR（确保低于买入下沿）
    atr = indicator.atr if indicator and indicator.atr else (recent_high - recent_low) * 0.05
    stop = round(entry_lo - 2 * atr, 2)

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
    }
