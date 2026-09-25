"""绩效指标（量化引擎地基⑥）。

抄 Vibe-Trading `backtest/metrics.py:308-358,503-664` 的口径：
总收益 / 年化 / 最大回撤 / 夏普 / 索提诺 / 胜率 / 盈亏比 / profit_factor / 最大连亏。
A 股年化按 252 交易日（Vibe-Trading `metrics.py:23-140` 的 A 股口径）。
"""

from __future__ import annotations

import math
from typing import Sequence


def _returns_from_equity(equity_curve: Sequence[float]) -> list[float]:
    """逐日收益。**跳过 None / 非正**（与同文件 `max_drawdown` 的防御一致）。

    2026-09-23 DSH 修（P2-5 · Claude R365）：修前只防 `prev`、**没防当前值**
    ⇒ 含停牌占位 None 的净值序列直接 `TypeError: unsupported operand type(s) for /`；
    而同文件 `max_drawdown` 却跳了 None ⇒ 防御是**选择性**的。
    """
    rets = []
    for i in range(1, len(equity_curve)):
        prev = equity_curve[i - 1]
        cur = equity_curve[i]
        if prev is None or cur is None or prev <= 0:
            continue
        rets.append(cur / prev - 1.0)
    return rets


def max_drawdown(equity_curve: Sequence[float]) -> float:
    """最大回撤（峰值到谷值，比例 0~1）。"""
    peak = float("-inf")
    mdd = 0.0
    for v in equity_curve:
        if v is None:
            continue
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd


def sharpe(returns: Sequence[float], periods_per_year: int = 252, rf: float = 0.0) -> float | None:
    if len(returns) < 2:
        return None
    n = len(returns)
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - 1)
    std = math.sqrt(var)
    if std == 0:
        return None
    return (mean - rf / periods_per_year) / std * math.sqrt(periods_per_year)


def sortino(returns: Sequence[float], periods_per_year: int = 252) -> float | None:
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    downside = [min(0.0, r) for r in returns]
    ds = math.sqrt(sum(r * r for r in downside) / len(returns))
    if ds == 0:
        return None
    return mean / ds * math.sqrt(periods_per_year)


def win_rate(trade_pnls: Sequence[float]) -> float | None:
    """胜率 = 盈利笔数 / 总笔数（盈亏比 = 平均盈利 / 平均亏损，两个口径分开算）。"""
    if not trade_pnls:
        return None
    wins = [p for p in trade_pnls if p > 0]
    return len(wins) / len(trade_pnls)


def profit_loss_ratio(trade_pnls: Sequence[float]) -> float | None:
    """盈亏比 = 平均盈利 / 平均亏损。

    **权威口径 = `app/services/exit_rules.summarize_exits`**（2026-09-23 DSH 裁决 · P1-4）：
    - **平局（pnl == 0）计入亏损组**（`p <= 0`）。修前 metrics **丢弃平局**、exit_rules 计入
      ⇒ 同一样本两处算出不同盈亏比（`[1, 0, -1]`：metrics **1.0** vs exit_rules **2.0**），
      而三线达标线用 `payoff > 1.5` 判定 ⇒ **会改达标结论**（Claude R365 复核 P1-4）。
    - 裁决理由：①`exit_rules` 是**既有三线达标线在用**的一方；②它**更保守**，符合团队核心信念「少亏 > 选股」。
    - 全 0 / 空样本 ⇒ `None`（与 `summarize_exits` 的 `avg_l > 0 else None` 逐字对齐）。
    """
    wins = [p for p in trade_pnls if p > 0]
    losses = [abs(p) for p in trade_pnls if p <= 0]
    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = sum(losses) / len(losses) if losses else 0.0
    if avg_l <= 0:
        return None
    return avg_w / avg_l


def profit_factor(trade_pnls: Sequence[float]) -> float | None:
    """profit_factor = 毛利 / 毛亏。"""
    gross_profit = sum(p for p in trade_pnls if p > 0)
    gross_loss = abs(sum(p for p in trade_pnls if p < 0))
    if gross_loss == 0:
        return None
    return gross_profit / gross_loss


def max_consecutive_losses(trade_pnls: Sequence[float]) -> int:
    cur = 0
    mx = 0
    for p in trade_pnls:
        if p < 0:
            cur += 1
            mx = max(mx, cur)
        else:
            cur = 0
    return mx


def compute_metrics(
    equity_curve: Sequence[float],
    trade_pnls: Sequence[float] | None = None,
    periods_per_year: int = 252,
) -> dict:
    """组合级绩效全集。equity_curve 为净值序列，trade_pnls 为逐笔已实现盈亏（可选）。

    无 trade_pnls 时，胜率/盈亏比/profit_factor/最大连亏 返回 None。
    """
    returns = _returns_from_equity(equity_curve)
    final = equity_curve[-1] if equity_curve else None
    start = equity_curve[0] if equity_curve else None
    total_return = (final / start - 1.0) if (final is not None and start and start > 0) else None

    n_periods = len(returns)
    annual_return = None
    if total_return is not None and n_periods > 0 and start and start > 0:
        annual_return = (1.0 + total_return) ** (periods_per_year / n_periods) - 1.0

    out: dict = {
        "n_periods": n_periods,
        "total_return": total_return,
        "annual_return": annual_return,
        "max_drawdown": max_drawdown(equity_curve),
        "sharpe": sharpe(returns, periods_per_year),
        "sortino": sortino(returns, periods_per_year),
    }
    if trade_pnls is not None:
        out.update({
            "trade_count": len(trade_pnls),
            "win_rate": win_rate(trade_pnls),
            "profit_loss_ratio": profit_loss_ratio(trade_pnls),
            "profit_factor": profit_factor(trade_pnls),
            "max_consecutive_losses": max_consecutive_losses(trade_pnls),
        })
    return out
