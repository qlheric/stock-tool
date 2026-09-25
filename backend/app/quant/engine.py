"""主循环引擎（量化引擎地基⑦）—— 回测 / 模拟盘 / 实盘共用一条流水线。

抄 ai-hedge-fund `run_cycle.py:6-8` 的核心思想：回测 = run_cycle 在历史上循环 + SimBroker，
paper = 同一条循环在 live clock 上，live = 接真实 broker。

一次 run_cycle（一个 rebalance 日）：
  signal → blend_signals → target_weights → apply_limits → build_orders → 执行 → CycleRecord

执行时遵循 A 股约束（涨跌停/T+1/现金不足），封板不可成交是**正常跳过**（记 skip），
不是账本错误；只有缺价等基建错误才 RAISE。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from app.quant import construction as con
from app.quant import execution as exe
from app.quant.ledger import Ledger, LedgerError
from app.quant.signal import Signal


@dataclass
class CycleRecord:
    """一轮 rebalance 的全链路记录（抄 ai-hedge-fund `pipeline/models.py:36-57`）。"""

    date: str
    signals: list = field(default_factory=list)
    conviction: dict = field(default_factory=dict)
    target_weights: dict = field(default_factory=dict)
    clamps: list = field(default_factory=list)
    orders: list = field(default_factory=list)
    fills: list = field(default_factory=list)   # 成交
    skips: list = field(default_factory=list)   # 封板/约束未成交（含原因）
    equity: float = 0.0
    cash: float = 0.0
    positions: dict = field(default_factory=dict)


def run_cycle(
    date: str,
    signals: Sequence[Signal],
    prices: dict[str, float],
    pre_closes: dict[str, float],
    ledger: Ledger,
    *,
    is_st_map: dict[str, bool] | None = None,
    strategy_weights: dict[str, float] | None = None,
    max_position_pct: float = 0.10,
    max_gross_exposure: float = 0.95,
    gross_target: float = 1.0,
    apply_cost: bool = True,
) -> CycleRecord:
    """执行一个 rebalance 日。prices/pre_closes 为当日成交参考价与昨收（涨跌停判定）。

    prices 必须覆盖全部持仓股（否则无法估值，RAISE——账本无法诚实估值 = 基建错误）。
    """
    is_st_map = is_st_map or {}
    # 估值（必须先估值，才能算目标股数）
    equity = float(ledger.equity(prices))

    conviction = con.blend_signals(signals, strategy_weights)
    weights = con.target_weights(conviction, gross_target=gross_target)
    weights, clamps = con.apply_limits(
        weights, max_position_pct=max_position_pct, max_gross_exposure=max_gross_exposure
    )

    orders = exe.build_orders(weights, ledger, prices, equity)

    fills: list[dict] = []
    skips: list[dict] = []
    for o in orders:
        pre_close = pre_closes.get(o.ts_code)
        is_st = is_st_map.get(o.ts_code, False)
        try:
            if o.side == "buy":
                e = ledger.buy(o.ts_code, o.qty, o.price, date, is_st=is_st,
                               pre_close=pre_close, apply_cost=apply_cost)
            else:
                e = ledger.sell(o.ts_code, o.qty, o.price, date, is_st=is_st,
                                pre_close=pre_close, apply_cost=apply_cost)
            fills.append({"ts_code": o.ts_code, "side": o.side, "qty": o.qty,
                          "price": o.price, "fee": float(e.fee)})
        except LedgerError as exc:
            # 封板/T+1/现金不足等约束未成交 = 正常跳过，留痕
            skips.append({"ts_code": o.ts_code, "side": o.side, "qty": o.qty,
                          "reason": str(exc)})

    rec = CycleRecord(
        date=date,
        signals=[s.model_dump() if hasattr(s, "model_dump") else s for s in signals],
        conviction=conviction,
        target_weights=weights,
        clamps=[c.__dict__ for c in clamps],
        orders=[o.__dict__ for o in orders],
        fills=fills,
        skips=skips,
        equity=float(ledger.equity(prices)),
        cash=float(ledger.cash),
        positions={k: v.qty for k, v in ledger.positions.items() if v.qty != 0},
    )
    return rec
