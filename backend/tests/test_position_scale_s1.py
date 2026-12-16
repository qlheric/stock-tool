# -*- coding: utf-8 -*-
"""B1 · S1 统一仓位入口 —— 零行为变化对照（2026-12-16）。

对 5 处数值闸门：旧判据（表格/布尔表达式）逐格对比统一入口新结果，必须完全一致。
"""
from __future__ import annotations

import pytest

from app.quant.position_scale import MODE_SCALES, position_scale
from app.services.regime_service import (
    STATE_CLIMAX,
    STATE_EBB,
    STATE_ICE,
    STATE_RECOVER,
    allow_new_positions,
    position_scale as regime_scale,
)


def test_unified_matches_old_regime_table():
    for mode in ("strict", "ice_only", "off"):
        for st in (STATE_ICE, STATE_EBB, STATE_RECOVER, STATE_CLIMAX):
            assert regime_scale(st, mode) == MODE_SCALES[mode][st]
            assert position_scale(state=st, mode=mode) == MODE_SCALES[mode][st]
    assert regime_scale(None, "strict") == 1.0 == position_scale(state=None, mode="strict")
    assert regime_scale("未知", "strict") == 1.0          # 保守放行
    assert allow_new_positions(STATE_ICE, "strict") is False
    with pytest.raises(ValueError):
        position_scale(state=STATE_ICE, mode="nope")
    with pytest.raises(ValueError):
        regime_scale(STATE_ICE, "unknown-mode")


def test_hybrid_gate_equiv():
    envs = ("退潮", "冰点")
    for gate in ("strict", "ice_only", "off"):
        for env in ("冰点", "退潮", "复苏", "高潮", "未知"):
            old_empty = (gate == "strict" and env in envs) or (gate == "ice_only" and env == "冰点")
            new_empty = position_scale(
                state=env, mode=gate, gate_envs=envs if gate == "strict" else None) <= 0.0
            assert new_empty == old_empty, (gate, env)


def test_morning_emotion_gate_equiv():
    from app.services.emotion_service import INTENSITY_SOFT

    for intensity in (0, 20, INTENSITY_SOFT - 0.01, INTENSITY_SOFT, INTENSITY_SOFT + 0.01, 80, 100):
        old_blocked = intensity < INTENSITY_SOFT
        new_blocked = position_scale(emotion_intensity=intensity,
                                     intensity_threshold=INTENSITY_SOFT) <= 0.0
        assert new_blocked == old_blocked, intensity


def test_money_effect_gate_allow_equiv():
    from app.services.money_effect_gate import money_effect_gate

    for v in (None, -3.0, -0.01, 0.0, 0.5, 1.0, 2.5):
        r = money_effect_gate(v)
        old_allow = v is None or v >= 0.0
        assert r["allow"] is old_allow, v


def test_crowding_scale_default_and_clamp():
    assert position_scale(state=STATE_ICE + "", mode="strict") == 0.0
    assert position_scale(crowding_scale=0.5) == 0.5
    assert position_scale(state=STATE_RECOVER, crowding_scale=0.5) == 0.5
    assert position_scale(state=STATE_ICE, crowding_scale=0.5) == 0.0
    assert 0.0 <= position_scale(crowding_scale=5.0) <= 1.0
