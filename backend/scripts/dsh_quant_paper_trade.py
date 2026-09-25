"""模拟盘（P2）—— 精选 top 5 人力可操作持仓，真实选股 + 显式止损，历史对照。

核心约束（老大 2026-09-22 定）：人力无法买入/盯盘 100 多只，持仓收敛到 **≤5 只集中 + 严格止损**。
- 选股：每日 strategy_evolution 精选 top 5（有止损优先 + score 降序 + 去重）
- 买入：选股日收盘价成交（尾盘选股 → 收盘买）
- 止损：用显式 stop_price（每策略算出的止损价），持有期 low<=stop 即卖（min(open,stop) 保守成交）
- 调仓：每周（5 交易日）rebalance 换新 top 5
- 仓位：5 只等权集中（每只 20%）

只读生产库，不写任何数据。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.evolution import StrategyEvolution
from app.models.kline import KlineDaily
from app.quant import metrics as met
from app.quant.ledger import Ledger, LedgerError
from app.quant import market_rules

sys.stdout.reconfigure(encoding="utf-8")

TOPN = 5
REBAL = 5  # 每 5 交易日调仓


def _isnan(v):
    return v is None or (isinstance(v, float) and v != v)


def load_daily_picks(db) -> dict[str, list]:
    """strategy_evolution 按 trade_date 分组精选 top 5（有止损优先 + score 降序 + 去重）。"""
    rows = db.execute(
        select(StrategyEvolution).order_by(StrategyEvolution.trade_date)
    ).scalars().all()
    by_date: dict[str, list] = defaultdict(list)
    for r in rows:
        by_date[r.trade_date].append(r)
    picks: dict[str, list] = {}
    for date, items in by_date.items():
        items.sort(key=lambda r: (0 if r.stop_price is not None else 1,
                                  -(r.score if r.score is not None else -1.0)))
        seen = set()
        top = []
        for r in items:
            code = r.ts_code or r.symbol
            if code in seen:
                continue
            seen.add(code)
            top.append(r)
            if len(top) >= TOPN:
                break
        picks[date] = top
    return picks


def main():
    db = SessionLocal()
    try:
        picks = load_daily_picks(db)
        dates = sorted(picks.keys())
        codes = sorted({(r.ts_code or r.symbol) for lst in picks.values() for r in lst})

        # kline 快照
        close_map = defaultdict(dict)
        open_map = defaultdict(dict)
        low_map = defaultdict(dict)
        preclose_map = defaultdict(dict)
        rows = db.execute(
            select(KlineDaily.ts_code, KlineDaily.trade_date,
                   KlineDaily.open, KlineDaily.close, KlineDaily.low, KlineDaily.pre_close)
            .where(KlineDaily.ts_code.in_(codes))
            .order_by(KlineDaily.ts_code, KlineDaily.trade_date)
        ).all()
        for ts, td, o, c, lo, pc in rows:
            close_map[ts][td] = c
            open_map[ts][td] = o
            low_map[ts][td] = lo
            preclose_map[ts][td] = pc
    finally:
        db.close()

    rebal_set = set(dates[::REBAL])
    ledger = Ledger(1_000_000)
    equity_curve: list[float] = []
    last_close: dict[str, float] = {}
    stop_prices: dict[str, float] = {}  # 当前持仓的显式止损价
    n_buy = n_stop = 0

    def _fill_prices(date, need):
        prices, pre_closes = {}, {}
        for code in need:
            c = close_map.get(code, {}).get(date)
            if _isnan(c):
                if code in ledger.positions and code in last_close:
                    prices[code] = last_close[code]
                continue
            prices[code] = float(c)
            pc = preclose_map.get(code, {}).get(date)
            if not _isnan(pc):
                pre_closes[code] = float(pc)
        return prices, pre_closes

    for date in dates:
        day_picks = picks.get(date, [])
        need = set(ledger.positions.keys()) | {(r.ts_code or r.symbol) for r in day_picks}
        for code in need:
            c = close_map.get(code, {}).get(date)
            if not _isnan(c):
                last_close[code] = float(c)
        prices, pre_closes = _fill_prices(date, need)

        # ---- 止损检查（每日）----
        for code in list(ledger.positions.keys()):
            stop = stop_prices.get(code)
            if stop is None:
                continue
            lo = low_map.get(code, {}).get(date)
            if _isnan(lo):
                continue
            if float(lo) <= stop:
                op = open_map.get(code, {}).get(date)
                sell_price = min(float(op) if not _isnan(op) else stop, stop)
                try:
                    ledger.sell(code, ledger.positions[code].qty, sell_price, date, apply_cost=True)
                    n_stop += 1
                    stop_prices.pop(code, None)
                except Exception:
                    pass

        # ---- rebalance 日：清旧 + 买新 top 5 ----
        if date in rebal_set:
            # 清仓（不在新 top 5 的）
            new_codes = {(r.ts_code or r.symbol) for r in day_picks if (r.ts_code or r.symbol) in prices}
            for code in list(ledger.positions.keys()):
                if code not in new_codes:
                    try:
                        ledger.sell(code, ledger.positions[code].qty, prices.get(code, 0), date, apply_cost=True)
                        stop_prices.pop(code, None)
                    except Exception:
                        pass
            # 等权买入 top 5（每只 20% 仓位）
            per_cash = float(ledger.equity(prices)) * 0.20 if prices else 0
            for r in day_picks:
                code = r.ts_code or r.symbol
                price = prices.get(code)
                if price is None or price <= 0 or r.stop_price is None:
                    continue
                # 封板检查
                pc = preclose_map.get(code, {}).get(date)
                if pc is not None and not market_rules.can_buy_at(price, pc, code):
                    continue
                qty = (int(per_cash / price) // 100) * 100
                if qty <= 0:
                    continue
                try:
                    ledger.buy(code, qty, price, date, pre_close=pc, apply_cost=True)
                    stop_prices[code] = float(r.stop_price)
                    n_buy += 1
                except LedgerError:
                    pass

        if prices:
            equity_curve.append(float(ledger.equity(prices)))
        else:
            equity_curve.append(equity_curve[-1] if equity_curve else 1_000_000.0)

    m = met.compute_metrics(equity_curve)
    print(f"=== 模拟盘（精选 top {TOPN} 人力可操作）· {dates[0]} ~ {dates[-1]} ===\n")
    print(f"交易日 {len(dates)} 个 / 买入 {n_buy} 笔 / 止损触发 {n_stop} 次")
    print(f"总收益 {m['total_return']*100:+.1f}% / 最大回撤 {m['max_drawdown']*100:.1f}% / 夏普 {m['sharpe']}")
    print(f"\n期末持仓 {len(ledger.positions)} 只 / 现金 {ledger.cash:.0f}")
    print(f"\n【结论】这就是「人力可操作 ≤5 只 + 严格止损」在真实选股上的 1 个月对照。")


if __name__ == "__main__":
    main()
