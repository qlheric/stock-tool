"""退出规则服务（固定止损 · 无止盈）—— 2026-09-11 立

依据（今晚亲验）：
  - 同 5 日持有下「固定止损 + 无止盈」把盈亏比 1.37 → 1.63~2.65、E(R) 0.94% → 1.14~1.27%（成本后），
    **三线达标线（胜率 + 盈亏比>1.5 + E(R)>0）首次三条件同时满足**；
  - 加止盈会把盈亏比压回 1.0~1.4；移动止损盈亏比更高但 E(R) 更低（提前锁盈砍赢家）→ **不加止盈、不用移动止损**。
  - 分线止损：短线 −8% / 波段 −5% / 长线 −3%（各自达标那一档）。
  - 🔴 **必须后复权**：`adj_price = raw_price × adj_factor`；用原始价判止损会因除权除息造成**假触发**
    （Claude Code 上一单的扫描未后复权，本模块补上，并提供前/后对照工具）。

本模块职责（纯函数，无 DB 依赖）：
  `exit_return(...)` 单笔退出收益；`summarize_exits(...)` 逐笔汇总（胜率/盈亏比/E(R)，可扣成本）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

LINE_STOP = {"short": -0.08, "mid": -0.05, "long": -0.03}     # 分线固定止损
DEFAULT_HOLD = 5
DEFAULT_COST = 0.002                                          # 双向成本（佣金+印花+滑点）

# 方向分档止损（2026-09-22 方向扫描证：止损是方向依赖的，不是普适真理）
#   - 反转（超跌反弹）：反转股先跌后涨，止损会砍掉「跌下去还会涨回来」的赢家 ⇒ 无止损（None）
#   - 低量能：止损有用（+6.2%→+13.9%）⇒ 维持 −5%
DIRECTION_STOP = {
    "reversal": None,     # 反转：无止损
    "lowturn": -0.05,     # 低量能：−5%
}


def stop_for_direction(direction: str | None) -> float | None:
    """方向 → 止损（None = 无止损）。未知方向回退 −5%（保守）。"""
    if direction in DIRECTION_STOP:
        return DIRECTION_STOP[direction]
    return -0.05


def adj(prices: Sequence[float], factors: Sequence[float] | None) -> list[float]:
    """后复权价：raw × adj_factor（factors 为空/None 则原样返回，用于对照）。

    注意：`factors` 可能是 numpy 数组 —— **不能用 `if factors` 判空**（数组真值歧义），
    这里统一用 `is None` / `len()` 判断（2026-09-11 回放脚本实测踩到并修复）。
    """
    if factors is None:
        return list(prices)
    try:
        if len(factors) == 0:
            return list(prices)
    except TypeError:
        return list(prices)
    return [float(p) * float(f) for p, f in zip(prices, factors)]


def _take(seq: Sequence[float] | None, n: int) -> list[float] | None:
    """安全切片：None → None；numpy 数组/list 均可。"""
    if seq is None:
        return None
    vals = list(seq)[:n]
    return vals if vals else None


@dataclass
class ExitResult:
    exit_reason: str        # 'stop' | 'time'
    exit_ret: float         # 含成本后的收益率（买入成本体现在 cost 参数）
    gross_ret: float        # 不含成本
    days_held: int
    r_multiple: float       # 收益 / 风险（|stop|）；>0 表示赚
    stop_triggered: bool


def exit_return(
    entry_price: float,
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    adj_factors: Sequence[float] | None = None,
    entry_adj_factor: float | None = None,
    stop_pct: float | None = -0.05,
    hold: int = DEFAULT_HOLD,
    cost: float = DEFAULT_COST,
    take_profit_pct: float | None = None,
) -> ExitResult:
    """单笔退出：逐日用**后复权**日内 low 判止损；同日同时触及止损/止盈 → 保守取止损。

    复权基准（🔴 显式契约，勿凭直觉）：
      - `entry_price` = **买入日原始价**；`entry_adj_factor` = **买入日**的 adj_factor；
      - `adj_factors` = **持仓各 bar** 的 adj_factor（与 opens/highs/lows/closes 等长）；
      - 内部统一到后复权：`e = entry_price × entry_adj_factor`，`bar_adj = raw × adj_factor`。
      - 踩坑记录（2026-09-11 DSH 单测抓到）：最初把"持仓首日因子"当成买入日因子用（`e = entry × adj_factors[0]`），
        在除权日会把买入成本放大 N 倍 → 止损判定全错。**复权基准必须由调用方显式给出**，
        不能拿次日因子套当日买入价。
      - `adj_factors=None`（或 `entry_adj_factor=None`）→ 按未复权处理，**仅供对照，生产必须传**。

    - `opens/highs/lows/closes`：买入日之后（t+1 起）的日线序列（长度 ≥1）
    """
    n = max(0, min(int(hold), len(closes)))
    if entry_price <= 0 or n == 0:
        return ExitResult("time", 0.0, 0.0, 0, 0.0, False)

    f_entry = float(entry_adj_factor) if entry_adj_factor else 1.0
    e = entry_price * f_entry
    stop_abs = e * (1.0 + stop_pct) if stop_pct is not None else None  # None = 无止损（反转方向）
    risk_abs = abs(stop_pct) if stop_pct is not None else 0.0          # R 倍数分母（无止损时 R 无定义，记 0）
    tp_abs = e * (1.0 + take_profit_pct) if take_profit_pct else None

    o = adj(_take(opens, n) or [], _take(adj_factors, n))
    h = adj(_take(highs, n) or [], _take(adj_factors, n))
    lo = adj(_take(lows, n) or [], _take(adj_factors, n))
    c = adj(_take(closes, n) or [], _take(adj_factors, n))

    for i in range(n):
        hit_stop = stop_abs is not None and lo[i] <= stop_abs
        hit_tp = tp_abs is not None and h[i] >= tp_abs
        if hit_stop:            # 保守：同日双触发取止损
            exit_px = min(o[i], stop_abs)
            gross = exit_px / e - 1.0
            return ExitResult("stop", gross - cost, gross, i + 1,
                              (gross - cost) / risk_abs if risk_abs else 0.0, True)
        if hit_tp:
            exit_px = max(o[i], tp_abs)
            gross = exit_px / e - 1.0
            return ExitResult("time", gross - cost, gross, i + 1,
                              (gross - cost) / risk_abs if risk_abs else 0.0, False)
    gross = c[-1] / e - 1.0
    return ExitResult("time", gross - cost, gross, n,
                      (gross - cost) / risk_abs if risk_abs else 0.0, False)


def summarize_exits(rets: Iterable[float], cost: float = 0.0) -> dict:
    """逐笔汇总：胜率 / 盈亏比 / E(R)（传净收益时 cost=0）。"""
    vals = [float(r) - cost for r in rets]
    n = len(vals)
    if n == 0:
        return {"n": 0, "win_rate": None, "payoff": None, "er": None}
    wins = [v for v in vals if v > 0]
    losses = [abs(v) for v in vals if v <= 0]
    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = sum(losses) / len(losses) if losses else 0.0
    return {"n": n, "win_rate": 100.0 * len(wins) / n,
            "payoff": (avg_w / avg_l) if avg_l > 0 else None,
            "er": 100.0 * sum(vals) / n}
