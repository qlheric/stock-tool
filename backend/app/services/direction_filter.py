"""方向过滤（低量能方向）服务 —— 2026-09-11 立

背景（DSH 亲验 + Claude Code 方向审计 + 口径裁决）：
  - `turn_proxy = vol / MA60(vol)` 的横截面 IC = −0.056（t=−2.33）；**系统现有选股 65~82% 落在高量能端**
    （脚本 `scripts/direction_audit_v0.py`），即长期站在因子错误一侧 → 这是三线胜率不达标的第一原因。
    （此因子 IC 结论 2026-09-22 仍成立——它是截面统计，不受涨停封板影响。）
  - 组合级对照（2 年、周频、含 0.2% 成本、每期 20 只）：
      追涨/高量能方向（现状）        胜率 36.3%  盈亏比 1.28  E(R)净 −2.12%/期  累计 −86.5%
      低量能方向（本模块过滤后）      胜率 51.9%  盈亏比 1.37  E(R)净 +0.94%/期  累计 ~~+105.9%~~（涨停幻觉，真实 +6.2%）
    ⚠️【2026-09-22 证伪】「低量能累计 +105.9%」是涨停股幻觉（6.5% 涨停股、94.7% 一字板买不进，贡献了几乎全部 alpha），
    真实可成交口径仅 +6.2%。本模块「低量能方向过滤」仍是「避高量能」的合理实现（高量能端 IC 为负是实的），
    但「低量能 = 真 alpha」的预期已作废；真实方向靠组合级引擎 + 进化闭环继续找。
    再叠加环境闸门（regime_service strict）+ 固定止损（exit_rules）→ 三线达标线三条件同时满足。

本模块职责（纯函数，数据源解耦，便于单测/回放/生产三处共用）：
  1. `compute_turn_proxy(volumes, window=60)` —— 相对成交量（低量能因子原料）
  2. `cross_section_pct(turn_map)` —— 当日横截面分位（0=最低量能，1=最高量能）
  3. `apply_direction_filter(candidates, ...)` —— 硬过滤（剔除 pct > cap）+ 软加权（z(−turn_proxy)×w）

反前视要求：`turn_proxy` 只允许用**截至 t 日（含）**的成交量；MA60 需 ≥ window 根 K 线，不足则
           标记 `dir_insufficient=True` 并**放行**（不因数据不足误杀），由调用方决定是否丢弃。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

DEFAULT_WINDOW = 60
DEFAULT_PCT_CAP = 0.80      # 横截面分位上限：> 0.80（最高量能 20%）剔除
DEFAULT_SOFT_WEIGHT = 0.30  # 软加权强度：score -= w * z(turn_proxy)


def compute_turn_proxy(volumes: Sequence[float], window: int = DEFAULT_WINDOW) -> float | None:
    """相对成交量 = 当日量 / 过去 window 日均量（含当日）。

    返回 None 表示历史不足（调用方按"数据不足→放行"处理，避免误杀）。
    """
    if volumes is None or len(volumes) < window:
        return None
    hist = list(volumes)[-window:]
    if any(v is None for v in hist):
        return None
    mean = sum(float(v) for v in hist) / window
    if mean <= 0:
        return None
    return float(volumes[-1]) / mean


def compute_ret20(returns: Sequence[float], window: int = 20) -> float | None:
    """20 日动量 = 过去 window 日累计收益（含当日）。低值 = 反转（超跌）。

    依据（2026-09-22 方向扫描）：反转（ret20 低值端）是涨停封板建模后唯一真 alpha
    （+45.1%，加环境闸门 +54.5%），而追涨（ret20 高值端）深亏。本函数供「反转方向」
    （`direction="reversal"`）使用，与低量能方向同构（低值保留、高值剔除）。
    返回 None 表示历史不足（数据不足→放行，避免误杀）。
    """
    if returns is None or len(returns) < window:
        return None
    # 派单 20260925-1746 §一：`None` 判定必须**先于** `float()`。
    # 原写法 `[float(v) for v in ...]` 遇到 `None` 先抛 `TypeError`，使下面那句守卫**不可达**；
    # 而调用侧（`factor_combo_service.apply_factor_combo`）吞异常 ⇒ 任何依赖本函数的修复静默空转。
    hist = list(returns)[-window:]
    if any(v is None for v in hist):
        return None
    hist = [float(v) for v in hist]
    cum = 1.0
    for r in hist:
        cum *= (1.0 + r)
    return cum - 1.0


def cross_section_pct(turn_map: Mapping[str, float]) -> dict[str, float]:
    """横截面分位（0=最低，1=最高）。并列取平均秩；空值不参与排名也不返回。

    实现为 rank/(n-1)（n==1 时返回 0.5），保证单只票不会因排名算法被误判为极端。
    """
    items = [(k, float(v)) for k, v in turn_map.items() if v is not None]
    n = len(items)
    if n == 0:
        return {}
    if n == 1:
        return {items[0][0]: 0.5}
    order = sorted(items, key=lambda kv: kv[1])
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and order[j + 1][1] == order[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0                    # 平均秩（0-based）
        pct = avg_rank / (n - 1)
        for k in range(i, j + 1):
            out[order[k][0]] = pct
        i = j + 1
    return out


@dataclass
class DirectionFilterConfig:
    pct_cap: float = DEFAULT_PCT_CAP
    soft_weight: float = DEFAULT_SOFT_WEIGHT
    enabled: bool = True


def _z_map(values: Mapping[str, float]) -> dict[str, float]:
    vals = [v for v in values.values() if v is not None]
    if len(vals) < 2:
        return {k: 0.0 for k in values}
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / len(vals)
    sd = var ** 0.5
    if sd == 0:
        return {k: 0.0 for k in values}
    return {k: ((v - mean) / sd if v is not None else 0.0) for k, v in values.items()}


def apply_direction_filter(
    candidates: Iterable[dict],
    turn_map: Mapping[str, float] | None = None,
    config: DirectionFilterConfig | None = None,
    direction: str = "lowturn",
    ret_map: Mapping[str, float] | None = None,
) -> dict:
    """对候选做方向过滤 + 软加权。

    参数
    ----
    candidates : 每项至少含 `ts_code`；可选 `score`（软加权会原地写入 `score_adj`，不改原 score）。
    turn_map   : ts_code → turn_proxy（direction="lowturn" 时用，缺省从 candidate['turn_proxy'] 取）。
    ret_map    : ts_code → ret20（direction="reversal" 时用，缺省从 candidate['ret20'] 取）。
    direction  : "lowturn"（低量能，默认）| "reversal"（反转，用 ret20，低值=超跌保留、高值=追涨剔除）。
    config     : pct_cap / soft_weight / enabled。

    返回
    ----
    {"kept": [...], "excluded": [...], "excluded_reasons": {ts_code: reason},
     "stats": {"n_in","n_kept","n_excluded","n_insufficient","pct_cap","soft_weight"}}
    每项新增字段：`dir_pct`（横截面分位）、`dir_insufficient`（数据不足）、`score_adj`（软加权后分数）。
    """
    cfg = config or DirectionFilterConfig()
    rows = [dict(c) for c in candidates]
    if not cfg.enabled or not rows:
        for r in rows:
            r.setdefault("dir_pct", None)
            r.setdefault("dir_insufficient", False)
            r["score_adj"] = r.get("score")
        return {"kept": rows, "excluded": [], "excluded_reasons": {},
                "stats": {"n_in": len(rows), "n_kept": len(rows), "n_excluded": 0,
                          "n_insufficient": 0, "pct_cap": cfg.pct_cap, "soft_weight": cfg.soft_weight,
                          "enabled": False}}

    # 组装方向因子：低量能用 turn_proxy，反应用 ret20（同构：低值保留、高值剔除）
    if direction == "reversal":
        src_map = ret_map
        src_key = "ret20"
    else:
        src_map = turn_map
        src_key = "turn_proxy"

    factors: dict[str, float] = {}
    insufficient: set[str] = set()
    for r in rows:
        code = str(r.get("ts_code"))
        v = src_map.get(code) if src_map else r.get(src_key)
        if v is None:
            insufficient.add(code)
        else:
            factors[code] = float(v)

    pct = cross_section_pct(factors)
    z = _z_map(factors)

    kept, excluded, reasons = [], [], {}
    for r in rows:
        code = str(r.get("ts_code"))
        r["dir_pct"] = pct.get(code)
        r["dir_insufficient"] = code in insufficient
        base = r.get("score")
        if code in factors:
            base_num = float(base) if isinstance(base, (int, float)) else 0.0
            r["score_adj"] = base_num - cfg.soft_weight * z.get(code, 0.0)
        else:
            r["score_adj"] = base
        if r["dir_pct"] is not None and r["dir_pct"] > cfg.pct_cap:
            reasons[code] = f"{src_key} 分位 {r['dir_pct']:.2f} > 上限 {cfg.pct_cap}"
            excluded.append(r)
        else:
            kept.append(r)

    return {"kept": kept, "excluded": excluded, "excluded_reasons": reasons,
            "stats": {"n_in": len(rows), "n_kept": len(kept), "n_excluded": len(excluded),
                      "n_insufficient": len(insufficient), "pct_cap": cfg.pct_cap,
                      "soft_weight": cfg.soft_weight, "enabled": True}}


def direction_score_bonus(turn_map: Mapping[str, float], weight: float = DEFAULT_SOFT_WEIGHT) -> dict[str, float]:
    """独立给出"低量能加分"（score += -w·z(turn_proxy)），供不便改调用方的入口使用。"""
    z = _z_map({k: v for k, v in turn_map.items() if v is not None})
    return {k: -weight * v for k, v in z.items()}
