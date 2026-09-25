"""组合构建 + 风险硬钳（量化引擎地基④）。

抄 ai-hedge-fund `portfolio/construction.py:29-89`（conviction 加权 + abstain 剔除）
+ `risk/limits.py:33-82`（per-name cap + gross cap + ClampEvent 审计）。

A 股口径：无个股做空，负 conviction ⇒ 目标权重 0（不持有），不做负向。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from app.quant.signal import Signal


@dataclass
class ClampEvent:
    """一次风控钳制事件（审计用，抄 ai-hedge-fund `limits.py:33-40`）。"""

    kind: str          # per_name / gross
    ts_code: str = ""
    before: float = 0.0
    after: float = 0.0
    reason: str = ""


def blend_signals(
    signals: Iterable[Signal], strategy_weights: dict[str, float] | None = None
) -> dict[str, float]:
    """按 ts_code 聚合信号 → conviction（净敞口观点）。

    - 同一股票多策略出信号，按策略权重加权平均 value；
    - abstained 信号从分子分母同时剔除（≠ 中性票）；
    - 全部 abstained 的股票不产生 conviction（= 无观点，不建仓）。
    """
    acc_num: dict[str, float] = {}
    acc_den: dict[str, float] = {}
    for s in signals:
        if s.is_abstained:
            continue  # 分子分母都剔除
        w = (strategy_weights or {}).get(s.model_name, 1.0)
        acc_num[s.ts_code] = acc_num.get(s.ts_code, 0.0) + w * s.value
        acc_den[s.ts_code] = acc_den.get(s.ts_code, 0.0) + w
    return {code: acc_num[code] / acc_den[code] for code in acc_num if acc_den.get(code, 0.0) > 0}


def target_weights(conviction: dict[str, float], gross_target: float = 1.0) -> dict[str, float]:
    """conviction → 目标权重。A 股只做多：负 conviction ⇒ 0。

    权重 = conviction / Σ|conviction| × gross_target（抄 construction.py:83-87）。
    """
    pos = {code: max(0.0, v) for code, v in conviction.items()}
    total = sum(pos.values())
    if total <= 0:
        return {}
    return {code: v / total * gross_target for code, v in pos.items() if v > 0}


def apply_limits(
    weights: dict[str, float],
    max_position_pct: float = 0.10,
    max_gross_exposure: float = 0.95,
) -> tuple[dict[str, float], list[ClampEvent]]:
    """风控硬钳（抄 ai-hedge-fund `limits.py:49-82`）。先 per-name，再 gross，两者幂等。

    - per-name：单票 > max_position_pct ⇒ 钳到 cap（保符号）；
    - gross：Σ > max_gross_exposure ⇒ 等比收缩；
    - 被钳掉的敞口留在现金、不重新分配（"conviction requests, risk disposes"）。
    """
    clamps: list[ClampEvent] = []
    out = dict(weights)

    # ① per-name cap
    for code, w in list(out.items()):
        if w > max_position_pct:
            clamps.append(ClampEvent(kind="per_name", ts_code=code, before=w, after=max_position_pct))
            out[code] = max_position_pct

    # ② gross cap（等比收缩，保符号）
    gross = sum(v for v in out.values() if v > 0)
    if gross > max_gross_exposure and gross > 0:
        scale = max_gross_exposure / gross
        for code in list(out.keys()):
            if out[code] > 0:
                before = out[code]
                out[code] = before * scale
                clamps.append(ClampEvent(kind="gross", ts_code=code, before=before, after=out[code]))

    return out, clamps
