# -*- coding: utf-8 -*-
"""日频情绪因子滚动时间序列 IC 骨架测试（任务18 P0-2）。

纯函数测试，不打网络不连库（防烧 tushare 配额），风格对齐 test_factor_admission。
覆盖：前向收益连乘 / 滚动 IC（单调正负向 + 样本不足 None）/ emotion_factor_ic 汇总 + 准入接线。
"""
import pytest

from app.services.emotion_factor_ic import (
    emotion_factor_ic,
    forward_returns,
    rolling_time_series_ic,
)


# ---------------- forward_returns 前向累计收益 ----------------

def test_forward_returns_h1():
    daily = {"d0": 1.0, "d1": 2.0, "d2": 3.0}
    r = forward_returns(daily, 1)
    assert r == {"d0": pytest.approx(0.02), "d1": pytest.approx(0.03)}  # d2 无次日


def test_forward_returns_h2_cumulative():
    daily = {"d0": 1.0, "d1": 2.0, "d2": 3.0, "d3": 4.0}
    r = forward_returns(daily, 2)
    assert r["d0"] == pytest.approx((1.02 * 1.03) - 1.0)  # 连乘
    assert "d2" not in r and "d3" not in r  # 尾部不足 2 日


# ---------------- rolling_time_series_ic 滚动 IC ----------------

def _dates(n):
    return [f"2024-01-{i + 1:02d}" for i in range(n)]


def test_rolling_ic_monotonic_positive_one():
    dates = _dates(30)
    factor = {d: float(i) for i, d in enumerate(dates)}
    fwd = {d: float(i) for i, d in enumerate(dates)}  # 同向单调 → Spearman=1
    ics = rolling_time_series_ic(factor, fwd, window=20, min_obs=5)
    assert ics[:4] == [None, None, None, None]  # 前 4 窗样本 <5
    assert all(v == pytest.approx(1.0) for v in ics[4:])  # corrcoef 浮点可能 0.9999...


def test_rolling_ic_anticorrelated_negative_one():
    dates = _dates(30)
    factor = {d: float(i) for i, d in enumerate(dates)}
    fwd = {d: float(29 - i) for i, d in enumerate(dates)}  # 反向单调 → Spearman=-1
    ics = rolling_time_series_ic(factor, fwd, window=20, min_obs=5)
    assert all(v == pytest.approx(-1.0) for v in ics[4:])


def test_rolling_ic_insufficient_never_calculates():
    dates = _dates(10)
    factor = {d: float(i) for i, d in enumerate(dates)}
    ics = rolling_time_series_ic(factor, dict(factor), window=5, min_obs=20)  # 永远凑不满 20
    assert all(v is None for v in ics)


# ---------------- emotion_factor_ic 汇总 + 准入接线 ----------------

def test_emotion_factor_ic_zero_variance_fails_admission():
    # 完全单调 → 每个窗口 IC=1.0、std=0 → t/p 无法计算 → 准入 FAIL（缺 t/p），方向仍判为 +
    dates = _dates(40)
    factor = {d: float(i) for i, d in enumerate(dates)}
    fwd_by_h = {h: dict(factor) for h in (1, 3, 5)}
    r = emotion_factor_ic(factor, fwd_by_h, horizons=(1, 3, 5), window=20, min_obs=5)
    assert set(r["horizons"]) == {1, 3, 5}
    assert r["horizons"][1]["mean"] == 1.0
    assert r["admission"]["verdict"] == "FAIL"
    assert r["admission"]["direction"] == "+"
    assert any("缺 t/p" in x for x in r["admission"]["reasons"])


def test_emotion_factor_ic_insufficient_observations():
    factor = {f"2024-01-{i + 1:02d}": float(i) for i in range(5)}  # 5 < min_obs 20
    fwd_by_h = {h: dict(factor) for h in (1, 3, 5)}
    r = emotion_factor_ic(factor, fwd_by_h, min_obs=20)
    assert "error" in r
    assert r["admission"] is None
