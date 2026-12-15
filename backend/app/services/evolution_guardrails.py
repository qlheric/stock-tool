# -*- coding: utf-8 -*-
"""自循环护栏 · 轻量三件套（B3 最小版 · 2026-12-16）。

背景：2026-10-13 进化自适应 v3 的「自循环护栏五件套」（purged walk-forward+CPCV、单次变更上限、
换手上限、可回滚、影子对照≥N天）只落地了第一件（oos_split），其余无实现。
本模块补**能现在做且低风险的三件**，并且**只接在因子权重变更入口**（`factor_weight_service`），
**不碰**已证伪的旧短线链 `master_strategy_service` 的权重流：

1. 单次变更上限 —— `clamp_weight_delta(old, new, max_step)`：单个因子权重一次变动幅度 ≤ max_step；
2. 换手上限 —— `check_turnover_cap(old, new, max_turnover)`：一次变更的总换手 = Σ|Δw| / Σw_old ≤ max_turnover；
3. 可回滚 —— `apply_with_snapshot()` 变更前落 `weight_snapshot`；`rollback_weights(snapshot_id)` 精确回退。

未做（登记待办）：完整多折 CPCV / 自动化 ≥N 天影子对照闭环 —— 等 2027-01 满 60 日样本后再评估。
"""
from __future__ import annotations

import datetime as dt
import json

from app.services.factor_weight_service import DEFAULT_WEIGHTS, FACTORS, validate_weights

# 默认阈值（保守起见；未来可调，但应走本模块并留快照）
MAX_STEP_DELTA = 0.5      # 单因子权重单次变更幅度上限（绝对值）
MAX_TURNOVER = 1.0        # 单次变更总换手上限（Σ|Δw| / Σw_old）


def clamp_weight_delta(old: dict, new: dict, max_step: float = MAX_STEP_DELTA) -> dict[str, float]:
    """单次变更上限：每个因子权重相对 old 的变动幅度夹到 ±max_step 内，返回截断后的权重。

    old 可为默认等权（空表时用 DEFAULT_WEIGHTS）。new 必须能被 validate_weights 接受。
    """
    if max_step < 0:
        raise ValueError("max_step 不能为负")
    old_w = validate_weights({**DEFAULT_WEIGHTS, **{k: v for k, v in (old or {}).items() if k in FACTORS}})
    new_w = validate_weights(new)
    out: dict[str, float] = {}
    for f in FACTORS:
        delta = new_w[f] - old_w[f]
        if delta > max_step:
            delta = max_step
        elif delta < -max_step:
            delta = -max_step
        out[f] = round(old_w[f] + delta, 10)
    if sum(out.values()) <= 0:
        raise ValueError("截断后权重全为 0（拒绝）")
    return out


def normalize_weights(weights: dict) -> dict[str, float]:
    """把权重归一化为和为 1（同一比例的口径，便于跨日比较换手）。"""
    w = validate_weights(weights)
    s = sum(w.values())
    return {f: w[f] / s for f in FACTORS}


def check_turnover_cap(old: dict, new: dict, max_turnover: float = MAX_TURNOVER) -> float:
    """换手上限：返回本次变更换手（Σ|Δw|/Σw_old）；超上限 ⇒ ValueError（红）。"""
    old_w = validate_weights({**DEFAULT_WEIGHTS, **{k: v for k, v in (old or {}).items() if k in FACTORS}})
    new_w = validate_weights(new)
    turnover = sum(abs(new_w[f] - old_w[f]) for f in FACTORS) / max(sum(old_w.values()), 1e-12)
    if turnover > max_turnover + 1e-12:
        raise ValueError(f"换手 {turnover:.4f} 超上限 {max_turnover}")
    return turnover


def snapshot_current_weights(db, reason: str = "") -> str:
    """把当前激活权重存一条快照，返回 snapshot_key。"""
    from app.models.weight_snapshot import WeightSnapshot
    from app.services.factor_weight_service import get_active_weights

    cur = get_active_weights(db)
    key = dt.datetime.now().strftime("%Y%m%d%H%M%S%f")[:18]
    db.add(WeightSnapshot(snapshot_key=key, from_version="", weights_json=json.dumps(cur, ensure_ascii=False),
                          reason=reason[:200], created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()
    return key


def apply_with_snapshot(db, new_weights: dict, version: str, effective_date: str,
                        reason: str = "", max_step: float = MAX_STEP_DELTA,
                        max_turnover: float = MAX_TURNOVER) -> dict:
    """带护栏的权重变更：先校验（截断步长 → 换手校验）→ 快照旧值 → 写新版本。

    超换手 ⇒ 抛 ValueError 且**不写任何东西**（快照也不写）。
    返回 {"version", "snapshot_key", "weights"}。
    """
    from app.services import factor_weight_service as fws

    old = fws.get_active_weights(db)
    clamped = clamp_weight_delta(old, new_weights, max_step=max_step)
    check_turnover_cap(old, clamped, max_turnover=max_turnover)   # 超限直接抛（红）
    snap_key = snapshot_current_weights(db, reason=reason or f"apply {version}")
    fws.set_active_weights(db, clamped, version, effective_date, source="guardrail")
    return {"version": version, "snapshot_key": snap_key, "weights": clamped}


def rollback_weights(db, snapshot_key: str) -> dict:
    """按快照精确回滚（写回旧权重、停用当前激活版本，rollback_of 记快照键）。"""
    from app.models.weight_snapshot import WeightSnapshot
    from app.services import factor_weight_service as fws

    row = db.query(WeightSnapshot).filter(WeightSnapshot.snapshot_key == snapshot_key).first()
    if row is None:
        raise ValueError(f"快照不存在: {snapshot_key}")
    weights = validate_weights(json.loads(row.weights_json))
    ver = f"rollback-{snapshot_key}"
    fws.set_active_weights(db, weights, ver, dt.date.today().isoformat(),
                           source="rollback", rollback_of=snapshot_key)
    return {"version": ver, "weights": weights}
