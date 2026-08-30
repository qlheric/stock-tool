"""趋势状态机：单周期趋势判断 + 强度评分 + 多周期共振（核心模块）。

规则（参照技术方案 5.2）：
- 单周期输入：某周期 K 线（日/周/月）
- 状态：上升 / 高位震荡 / 下降 / 低位震荡
- 强度 0-100：均线排列基础分 + 斜率 + 乖离率 + 发散度
- 多周期共振：以周线定方向、日线定节奏，输出交易含义与关注度
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.indicators.smooth import ma as _ma

# 状态
UP = "上升"
HIGH_SIDE = "高位震荡"
DOWN = "下降"
LOW_SIDE = "低位震荡"

# 共振分类
RESONANCE_LABELS = {
    "main_up": "主升共振",
    "pullback_buy": "回踩买点区",
    "bounce_sell": "反抽卖出区",
    "bearish": "空头趋势",
    "high_watch": "高位震荡观望",
    "low_watch": "低位震荡观察",
    "neutral": "震荡观望",
}


def _resample(df: pd.DataFrame, freq: str) -> pd.DataFrame:
    """日K -> 周/月K（OHLC 聚合）。freq: 'W-FRI'（周）/ 'ME'（月）。"""
    if len(df) < 2:
        return df
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"])
    out = out.set_index("date")
    agg = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "vol": "sum",
    }
    if "amount" in out.columns:
        agg["amount"] = "sum"
    resampled = out.resample(freq).agg(agg).dropna(subset=["close"])
    resampled = resampled.reset_index()
    resampled["date"] = resampled["date"].dt.strftime("%Y-%m-%d")
    return resampled


def resample_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """日K -> 周K（每周五收盘聚合）。"""
    return _resample(df, "W-FRI")


def resample_monthly(df: pd.DataFrame) -> pd.DataFrame:
    """日K -> 月K（月末聚合）。"""
    return _resample(df, "ME")


def detect_trend(df: pd.DataFrame, ma_periods: tuple = (5, 10, 20, 60)) -> dict:
    """单周期趋势状态机。

    返回：{state, strength, detail:{slope, bias, spread}, close, ma20}
    """
    if len(df) < max(ma_periods) + 5:
        return {"state": "数据不足", "strength": 0, "detail": {}}

    close = df["close"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()

    ma5 = _ma(close, ma_periods[0])
    ma10 = _ma(close, ma_periods[1])
    ma20 = _ma(close, ma_periods[2])
    ma60 = _ma(close, ma_periods[3])

    c = close[-1]
    m5, m10, m20, m60 = ma5[-1], ma10[-1], ma20[-1], ma60[-1]

    # ---- 状态判定 ----
    bullish, bearish = _ma_alignment(m5, m10, m20, m60)

    if bullish and c > m20:
        state = UP
    elif bearish and c < m20:
        state = DOWN
    else:
        # 震荡：按价格在近120日高低点位置分高低（窗口覆盖趋势尾部，避免横盘区灵敏度）
        n_window = min(120, len(close))
        hh = np.max(high[-n_window:])
        ll = np.min(low[-n_window:])
        pos = (c - ll) / (hh - ll) if hh > ll else 0.5
        state = HIGH_SIDE if pos >= 0.5 else LOW_SIDE

    # ---- 强度评分 ----
    strength = _calc_strength(state, close, ma20, m5, m20, m60)

    return {
        "state": state,
        "strength": round(strength, 1),
        "close": round(c, 2),
        "ma20": round(m20, 2) if not np.isnan(m20) else None,
    }


def _ma_alignment(m5, m10, m20, m60, spread_threshold: float = 0.005) -> tuple[bool, bool]:
    """均线排列判断（含粘合容差）。

    要求：MA5 与 MA60 差距 >= spread_threshold（默认 0.5%），否则视为均线纠缠（震荡）。
    避免横盘时微小方向被误判为上升/下降。
    """
    if any(np.isnan(x) for x in (m5, m10, m20, m60)) or m60 <= 0:
        return False, False
    spread = abs(m5 / m60 - 1)
    if spread < spread_threshold:
        return False, False
    return m5 > m10 > m20 > m60, m5 < m10 < m20 < m60


def _calc_strength(state: str, close: np.ndarray, ma20: np.ndarray, m5, m20, m60) -> float:
    """强度 0-100：基础分 + 斜率 + 乖离 + 发散。"""
    if state == "数据不足":
        return 0.0

    base = {"上升": 50, "下降": 50, "高位震荡": 40, "低位震荡": 40}[state]

    # 斜率：MA20 近5根变化率（%）
    slope = 0.0
    if len(close) >= 25 and not np.isnan(ma20[-5]) and not np.isnan(ma20[-1]) and ma20[-5] > 0:
        pct = (ma20[-1] / ma20[-5] - 1) * 100
        slope = min(20, abs(pct) * 10)  # ±2% 斜率 -> 满分20

    # 乖离率：close 与 MA20 偏离（%）
    bias = 0.0
    c, m = close[-1], ma20[-1]
    if not np.isnan(m) and m > 0:
        b = abs(c / m - 1) * 100
        bias = min(15, b * 5)  # ±3% 乖离 -> 满分15

    # 发散度：MA5-MA20 与 MA20-MA60 的平均间距（%）
    spread = 0.0
    if not any(np.isnan(x) for x in (m5, m20, m60)) and m20 > 0:
        s1 = abs(m5 / m20 - 1) * 100
        s2 = abs(m20 / m60 - 1) * 100
        spread = min(15, (s1 + s2) * 3)  # ±2.5% 平均间距 -> 满分15

    # 方向修正：下降趋势给负向斜率/乖离贡献
    if state == DOWN:
        score = base + slope + bias + spread
    else:
        score = base + slope + bias + spread

    return max(0, min(100, score))


def analyze_trends(df: pd.DataFrame) -> dict:
    """多周期趋势分析：日/周/月三周期 + 共振分类。

    输入：日K DataFrame（date/open/high/low/close/vol）。
    返回：{daily, weekly, monthly, resonance:{label, level, desc}}
    """
    daily = detect_trend(df)
    # 周线：300 交易日约 60 根周K，用 5/10/20/30 周期（30周≈150交易日）
    weekly = (
        detect_trend(resample_weekly(df), ma_periods=(5, 10, 20, 30))
        if len(df) >= 100
        else {"state": "数据不足", "strength": 0, "detail": {}}
    )
    # 月线：用 3/6/12/24 周期（24月≈500交易日）
    monthly = (
        detect_trend(resample_monthly(df), ma_periods=(3, 6, 12, 24))
        if len(df) >= 200
        else {"state": "数据不足", "strength": 0, "detail": {}}
    )

    resonance = _classify_resonance(daily["state"], weekly["state"])

    return {"daily": daily, "weekly": weekly, "monthly": monthly, "resonance": resonance}


def _classify_resonance(daily: str, weekly: str) -> dict:
    """周线定方向、日线定节奏。"""
    if weekly == UP and daily == UP:
        return {"label": RESONANCE_LABELS["main_up"], "level": 5, "desc": "周线上升+日线上升，主升行情"}
    if weekly == UP and daily in (DOWN, LOW_SIDE):
        return {"label": RESONANCE_LABELS["pullback_buy"], "level": 4, "desc": "周线上升+日线回调，回踩买点区"}
    if weekly == UP:
        return {"label": RESONANCE_LABELS["high_watch"], "level": 3, "desc": "周线上升+日线高位震荡，观望等回调"}
    if weekly == DOWN and daily in (UP, HIGH_SIDE):
        return {"label": RESONANCE_LABELS["bounce_sell"], "level": 4, "desc": "周线下降+日线反弹，反抽卖出区"}
    if weekly == DOWN and daily == DOWN:
        return {"label": RESONANCE_LABELS["bearish"], "level": 1, "desc": "周线下降+日线下降，空头趋势"}
    if weekly == DOWN:
        return {"label": RESONANCE_LABELS["low_watch"], "level": 2, "desc": "周线下降+日线低位震荡，观察企稳"}
    if weekly in ("数据不足", "高位震荡") and daily == LOW_SIDE:
        return {"label": RESONANCE_LABELS["low_watch"], "level": 2, "desc": "日线低位震荡，观察企稳"}
    return {"label": RESONANCE_LABELS["neutral"], "level": 3, "desc": "震荡市况，多看少动"}
