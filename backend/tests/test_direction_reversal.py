"""方向分档单测：反转方向（ret20）+ 无止损 + 方向分档映射。"""

from __future__ import annotations

import pytest

from app.services.direction_filter import (
    apply_direction_filter,
    compute_ret20,
    compute_turn_proxy,
)
from app.services.exit_rules import exit_return, stop_for_direction


# ---------- compute_ret20 ----------

def test_compute_ret20_cumulative():
    # 20 日每日 +1%，累计 = 1.01^20 - 1 ≈ 0.2202
    returns = [0.01] * 20
    assert compute_ret20(returns) == pytest.approx(1.01 ** 20 - 1, rel=1e-6)


def test_compute_ret20_insufficient():
    assert compute_ret20([0.01] * 5) is None  # 不足 20 根


def test_compute_ret20_negative_reversal():
    # 20 日每日 -2%，累计 = 0.98^20 - 1 < 0（反转信号）
    returns = [-0.02] * 20
    assert compute_ret20(returns) < 0


# ---------- apply_direction_filter 反转方向 ----------

def test_reversal_direction_uses_ret20():
    cands = [
        {"ts_code": "A", "score": 10, "ret20": -0.30},  # 超跌（反转，应保留）
        {"ts_code": "B", "score": 10, "ret20": -0.20},
        {"ts_code": "C", "score": 10, "ret20": +0.50},  # 追涨（应剔除）
    ]
    r = apply_direction_filter(cands, direction="reversal", ret_map={
        "A": -0.30, "B": -0.20, "C": 0.50,
    })
    kept = {x["ts_code"] for x in r["kept"]}
    assert "C" not in kept  # 追涨（高 ret20）被剔除
    assert "A" in kept and "B" in kept


def test_reversal_soft_weight_negative():
    # 反转方向：软加权 score_adj = score - w·z(ret20)，超跌（z 负）加分
    cands = [{"ts_code": "A", "score": 10, "ret20": -0.30}]
    r = apply_direction_filter(cands, direction="reversal", ret_map={"A": -0.30})
    # 单只票 z=0（_z_map 单票返回 0），score_adj == score
    assert r["kept"][0]["score_adj"] == 10


def test_lowturn_still_default():
    # 默认 direction 仍是低量能（向后兼容）
    cands = [{"ts_code": "A", "score": 10, "turn_proxy": 0.5}]
    r = apply_direction_filter(cands, turn_map={"A": 0.5})
    assert r["kept"][0]["dir_pct"] is not None


# ---------- stop_for_direction ----------

def test_stop_for_direction_reversal_none():
    assert stop_for_direction("reversal") is None  # 反转无止损


def test_stop_for_direction_lowturn():
    assert stop_for_direction("lowturn") == -0.05


def test_stop_for_direction_unknown_default():
    assert stop_for_direction("unknown") == -0.05


# ---------- exit_return 无止损 ----------

def test_exit_return_no_stop():
    # stop_pct=None：不触发止损，持有到期按收盘
    r = exit_return(
        entry_price=10.0,
        opens=[9.0, 9.0, 9.0],    # 开盘跌到 9（若止损会触发）
        highs=[10.0, 10.0, 10.0],
        lows=[8.0, 8.0, 8.0],     # 低点 8（跌破 -20%，但无止损）
        closes=[9.5, 9.6, 9.8],
        stop_pct=None,
        hold=3,
        cost=0.0,
    )
    assert r.stop_triggered is False  # 无止损，不触发
    assert r.exit_reason == "time"    # 持有到期
    assert r.days_held == 3


def test_exit_return_with_stop():
    # stop_pct=-0.05：跌破止损触发
    r = exit_return(
        entry_price=10.0,
        opens=[9.4, 9.0, 9.0],
        highs=[10.0, 9.5, 9.5],
        lows=[9.4, 9.0, 9.0],
        closes=[9.4, 9.1, 9.2],
        stop_pct=-0.05,
        hold=3,
        cost=0.0,
    )
    assert r.stop_triggered is True
    assert r.exit_reason == "stop"
