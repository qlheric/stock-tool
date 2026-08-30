"""趋势状态机单元测试。"""
import numpy as np
import pandas as pd
import pytest

from app.signals.trend import (
    UP, DOWN, HIGH_SIDE, LOW_SIDE,
    _classify_resonance, analyze_trends, detect_trend, resample_monthly, resample_weekly,
)


def make_df(close, high=None, low=None, vol=None, freq="D"):
    n = len(close)
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=n, freq=freq).strftime("%Y-%m-%d"),
            "open": close,
            "high": high if high is not None else np.array(close) * 1.01,
            "low": low if low is not None else np.array(close) * 0.99,
            "close": close,
            "vol": vol if vol is not None else [100] * n,
        }
    )


class TestResample:
    def test_weekly(self):
        """20 个交易日 -> 4 根周K（W-FRI）。"""
        df = make_df(np.arange(1, 21, dtype=float))
        wk = resample_weekly(df)
        assert len(wk) == 4
        assert wk["close"].iloc[-1] == pytest.approx(20.0)
        assert wk["open"].iloc[0] == pytest.approx(1.0)

    def test_monthly(self):
        """90 个交易日从1月初开始 -> 3~4 根月K。"""
        df = make_df(np.arange(1, 91, dtype=float))
        mo = resample_monthly(df)
        assert 3 <= len(mo) <= 6
        assert mo["close"].iloc[-1] == pytest.approx(90.0)


class TestDetectTrend:
    def test_uptrend(self):
        """持续上涨：多头排列 -> 上升。"""
        close = np.linspace(10, 30, 120) + np.sin(np.arange(120)) * 0.2
        df = make_df(close)
        r = detect_trend(df)
        assert r["state"] == UP
        assert r["strength"] > 50

    def test_downtrend(self):
        """持续下跌：空头排列 -> 下降。"""
        close = np.linspace(30, 10, 120) + np.sin(np.arange(120)) * 0.2
        df = make_df(close)
        r = detect_trend(df)
        assert r["state"] == DOWN
        assert r["strength"] > 50

    def test_sideways_high(self):
        """高位横盘：涨120天后横盘60天（位置窗口覆盖趋势尾部）-> 高位震荡。"""
        rng = np.random.default_rng(3)
        close = np.concatenate([np.linspace(10, 20, 120), np.full(60, 19.8)])
        close[120:] += rng.normal(0, 0.05, 60)
        df = make_df(close)
        r = detect_trend(df)
        assert r["state"] == HIGH_SIDE

    def test_sideways_low(self):
        """低位横盘：跌120天后横盘60天 -> 低位震荡。"""
        rng = np.random.default_rng(4)
        close = np.concatenate([np.linspace(20, 10, 120), np.full(60, 10.2)])
        close[120:] += rng.normal(0, 0.05, 60)
        df = make_df(close)
        r = detect_trend(df)
        assert r["state"] == LOW_SIDE

    def test_insufficient_data(self):
        df = make_df(np.arange(1, 20, dtype=float))
        r = detect_trend(df)
        assert r["state"] == "数据不足"


class TestResonance:
    def test_main_up(self):
        """端到端：长期上升+近期加速 -> 主升共振。"""
        rng = np.random.default_rng(7)
        n = 500
        base = np.linspace(10, 30, n)
        close = base + np.linspace(0, 5, n) + rng.normal(0, 0.08, n)
        df = make_df(close)
        r = analyze_trends(df)
        assert r["resonance"]["label"] == "主升共振"
        assert r["resonance"]["level"] == 5

    def test_three_periods_present(self):
        rng = np.random.default_rng(7)
        n = 500
        close = np.linspace(10, 30, n) + rng.normal(0, 0.1, n)
        r = analyze_trends(make_df(close))
        assert "daily" in r and "weekly" in r and "monthly" in r
        assert r["daily"]["state"] == UP

    # ---- 共振分类逻辑单测（直接测 _classify_resonance）----

    def test_classify_main_up(self):
        assert _classify_resonance(UP, UP)["label"] == "主升共振"

    def test_classify_pullback(self):
        assert _classify_resonance(DOWN, UP)["label"] == "回踩买点区"
        assert _classify_resonance(LOW_SIDE, UP)["label"] == "回踩买点区"

    def test_classify_bounce(self):
        assert _classify_resonance(UP, DOWN)["label"] == "反抽卖出区"
        assert _classify_resonance(HIGH_SIDE, DOWN)["label"] == "反抽卖出区"

    def test_classify_bearish(self):
        r = _classify_resonance(DOWN, DOWN)
        assert r["label"] == "空头趋势"
        assert r["level"] == 1
