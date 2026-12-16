# -*- coding: utf-8 -*-
"""拥挤度开关（B4 最小版）单测 —— 2026-12-16。"""
from __future__ import annotations

from app.services import crowding_service as cs


def test_is_crowded_boundaries():
    assert cs.is_crowded(2.01, True) is True
    assert cs.is_crowded(2.0, True) is False      # 严格 > 2 倍
    assert cs.is_crowded(1.99, True) is False
    assert cs.is_crowded(2.5, False) is False     # 未创 60 日新高
    assert cs.is_crowded(None, True) is False     # 缺数保守不扣


def test_crowding_scale_of():
    assert cs.crowding_scale_of(2.5, True) == 0.5
    assert cs.crowding_scale_of(1.2, True) == 1.0
    assert cs.crowding_scale_of(2.5, False) == 1.0


def test_new_high_window():
    assert cs._new_high([1.0, 1.1, 1.2]) is True
    assert cs._new_high([1.0, 1.3, 1.2]) is False
    assert cs._new_high([]) is False
    # 只认最近 60 个：前 61 个里最早的极高值不应压住窗口
    series = [5.0] + [1.0] * 59 + [1.01]
    assert cs._new_high(series) is True


def test_compute_board_crowding():
    rows = [{"board": "A", "sym": f"00000{i}", "turnover_rate": 10.0} for i in range(5)]
    rows.append({"board": "B", "sym": "600000", "turnover_rate": 10.0})   # 成分只有 1 只 ⇒ 跳过
    series = {"A": [("2026-12-01", 1.0), ("2026-12-02", 2.0)],
              "B": [("2026-12-01", 1.0)]}
    out = cs.compute_board_crowding(rows, series, market_avg=4.0)
    assert len(out) == 1 and out[0]["board"] == "A"
    assert out[0]["turnover_ratio"] == 2.5 and out[0]["is_new_high"] is True
    assert out[0]["crowded"] is True and out[0]["crowding_scale"] == 0.5
    assert cs.compute_board_crowding(rows, series, market_avg=None) == []


def test_compute_board_crowding_not_new_high():
    rows = [{"board": "A", "sym": f"00000{i}", "turnover_rate": 10.0} for i in range(5)]
    series = {"A": [("2026-12-01", 5.0), ("2026-12-02", -3.0)]}
    out = cs.compute_board_crowding(rows, series, market_avg=4.0)
    assert out[0]["is_new_high"] is False and out[0]["crowded"] is False
    assert out[0]["crowding_scale"] == 1.0


def test_settings_default_off():
    from app.core.config import settings

    assert settings.crowding_gate_enabled is False
