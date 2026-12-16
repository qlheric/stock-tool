# -*- coding: utf-8 -*-
"""统一仓位入口 S1（B1 · 2026-12-16）。

背景（`2026-10-13 v3 §8`）：空仓/降仓闸门散落 8 处硬编码。S1 = 先抽一个**无 DB 依赖的纯函数**
统一入口，让数值闸门都调用它（判据原样搬，**零行为变化**）；S2 才挂可学习权重。

本模块只收口「数值型市场级闸门」（5 处）：
  - regime_service.position_scale（环境态 → 仓位系数）
  - quant/hybrid.py 环境闸门（strict/ice_only 空仓判断）
  - ultimate_strategy_service（经 regime_service 的 scale 自动同源）
  - morning_service 早盘宝情绪闸（强度 < INTENSITY_SOFT ⇒ 拦截）
  - money_effect_gate 赚钱效应红灯 ⇒ allow=False
**不**收：emotion_service 的阶段文案、risk_service 的预警文案（纯文案）；
position_service 的单票凯利（可 >1.0，语义不是市场级 w∈[0,1] —— 记 S2 待办）。

口径（与旧逐值一致）：
  - 未知 mode ⇒ ValueError（同 regime_service 旧行为）
  - state=None（样本不足）→ 1.0 保守放行；未知 state → 1.0（保守放行，旧 hybrid 即如此）
  - 有效因子连乘后钳制 [0, 1]
  - `crowding_scale` 为 B4 预留，默认 1.0（不改变任何现有结果）
"""
from __future__ import annotations

STATE_ICE = "冰点"
STATE_EBB = "退潮"
STATE_RECOVER = "复苏"
STATE_CLIMAX = "高潮"

MODE_SCALES: dict[str, dict[str, float]] = {
    "strict": {STATE_ICE: 0.0, STATE_EBB: 0.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0},
    "ice_only": {STATE_ICE: 0.0, STATE_EBB: 1.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0},
    "off": {STATE_ICE: 1.0, STATE_EBB: 1.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0},
}


def position_scale(*, state: str | None = None, mode: str = "strict",
                   gate_envs: tuple[str, ...] | None = None,
                   emotion_intensity: float | None = None,
                   intensity_threshold: float | None = None,
                   money_gate: str | None = None,
                   crowding_scale: float = 1.0) -> float:
    """统一仓位系数（0~1）。传入哪些因子就只按其连乘；未传入的因子不参与。"""
    table = MODE_SCALES.get(mode)
    if table is None:
        raise ValueError(f"unknown env_gate_mode: {mode}（可选 strict / ice_only / off）")
    w = 1.0
    if state is not None:
        if gate_envs is not None:
            # hybrid strict 旧判据：env ∈ cfg.gate_envs ⇒ 空仓
            w *= 0.0 if state in gate_envs else 1.0
        else:
            w *= float(table.get(state, 1.0))
    if emotion_intensity is not None and intensity_threshold is not None:
        if float(emotion_intensity) < float(intensity_threshold):
            w = 0.0
    if money_gate is not None and str(money_gate).lower() == "red":
        w = 0.0
    w *= float(crowding_scale)
    return max(0.0, min(1.0, w))
