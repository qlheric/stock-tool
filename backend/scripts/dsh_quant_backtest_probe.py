"""量化引擎最小回测探针：tail_pick 信号 → 组合级回测 → 净值曲线 + 绩效。

只读生产库，不写任何数据。用途 = 验证 P0 组合级回测引擎地基能正确跑通：
信号 → 组合构建 → 风控钳制 → 执行（A股规则）→ 账本 → 净值 → 绩效。

信号源：tail_pick（盘尾宝，pick_date + confidence + direction）。
成交口径：选股日当日收盘价成交（尾盘选股 → 尾盘买，时间自洽，无前视）。
"""

from __future__ import annotations

import os
import sys

# 让 `app` 包可导入（脚本在 backend/scripts 下，sys.path[0] 是脚本目录）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from collections import defaultdict

from sqlalchemy import text

from app.core.database import SessionLocal
from app.quant import metrics as met
from app.quant.engine import run_cycle
from app.quant.ledger import Ledger
from app.quant.signal import from_confidence

# confidence 文本 → 0~1 置信度（tail_pick 用 强/中/弱）
_CONF = {"强": 0.8, "中": 0.5, "弱": 0.2}


def load_signals(db, start: str, end: str) -> dict[str, list]:
    """tail_pick → {pick_date: [Signal]}。

    实测口径：tail_pick 的 direction 全为 'hold'（历史采集口径），真买入信号 =
    confidence ∈ {强, 中}（『观望』152 条是观察名单，不作为信号）。
    """
    rows = db.execute(
        text(
            "SELECT pick_date, ts_code, confidence FROM tail_pick "
            "WHERE pick_date >= :s AND pick_date <= :e AND confidence IN ('强', '中')"
        ),
        {"s": start, "e": end},
    ).fetchall()
    out: dict[str, list] = defaultdict(list)
    for pick_date, ts_code, conf in rows:
        c = _CONF.get((conf or "中"), 0.5)
        out[pick_date].append(
            from_confidence("tail", ts_code, pick_date, direction=1, confidence=c * 100)
        )
    return dict(out)


def load_kline(db, codes: list[str], start: str, end: str) -> dict[str, dict[str, dict]]:
    """→ {ts_code: {trade_date: {open, close, pre_close}}}。"""
    if not codes:
        return {}
    from app.models.kline import KlineDaily
    from sqlalchemy import select

    kline: dict[str, dict[str, dict]] = defaultdict(dict)
    rows = db.execute(
        select(
            KlineDaily.ts_code, KlineDaily.trade_date,
            KlineDaily.open, KlineDaily.close, KlineDaily.pre_close,
        )
        .where(
            KlineDaily.ts_code.in_(codes),
            KlineDaily.trade_date >= start,
            KlineDaily.trade_date <= end,
        )
        .order_by(KlineDaily.ts_code, KlineDaily.trade_date)
    ).all()
    for ts_code, trade_date, o, c, pc in rows:
        kline[ts_code][trade_date] = {"open": o, "close": c, "pre_close": pc}
    return dict(kline)


def main():
    db = SessionLocal()
    try:
        start, end = "2026-08-14", "2026-09-22"
        signals = load_signals(db, start, end)
        codes = sorted({s.ts_code for lst in signals.values() for s in lst})
        kline = load_kline(db, codes, start, end)

        # 交易日历 = 区间内 kline_daily 的 distinct trade_date（升序）
        dates = [
            r[0]
            for r in db.execute(
                text(
                    "SELECT DISTINCT trade_date FROM kline_daily "
                    "WHERE trade_date >= :s AND trade_date <= :e ORDER BY trade_date"
                ),
                {"s": start, "e": end},
            ).fetchall()
        ]
    finally:
        db.close()

    ledger = Ledger(1_000_000)
    equity_curve: list[float] = []
    last_close: dict[str, float] = {}  # 停牌 ffill 估值视图
    n_cycles = 0
    n_fills = 0
    n_skips = 0

    for date in dates:
        day_signals = signals.get(date, [])
        # 今日持仓 + 今日信号涉及的代码
        need = set(ledger.positions.keys()) | {s.ts_code for s in day_signals}
        prices: dict[str, float] = {}
        pre_closes: dict[str, float] = {}
        for code in need:
            row = kline.get(code, {}).get(date)
            if row is None:
                # 停牌或上市前：持仓用 ffill，信号股跳过
                if code in ledger.positions and code in last_close:
                    prices[code] = last_close[code]
                continue
            c = row["close"]
            if c is None:
                if code in ledger.positions and code in last_close:
                    prices[code] = last_close[code]
                continue
            prices[code] = float(c)
            last_close[code] = float(c)
            if row["pre_close"] is not None:
                pre_closes[code] = float(row["pre_close"])

        rec = run_cycle(date, day_signals, prices, pre_closes, ledger,
                        max_position_pct=0.10, max_gross_exposure=0.95)
        n_cycles += 1
        n_fills += len(rec.fills)
        n_skips += len(rec.skips)
        equity_curve.append(rec.equity)

    m = met.compute_metrics(equity_curve)
    print(f"交易日 {len(dates)} 个 / run_cycle {n_cycles} 次")
    print(f"信号股 {len(codes)} 只 / 成交 {n_fills} 笔 / 约束跳过 {n_skips} 笔")
    print(f"期末权益 {equity_curve[-1]:.2f}（初始 1,000,000）")
    print(f"总收益 {m['total_return']*100:+.2f}% / 年化 {m['annual_return']*100:+.2f}%")
    print(f"最大回撤 {m['max_drawdown']*100:.2f}% / 夏普 {m['sharpe']}")
    print(f"期末持仓 {len(ledger.positions)} 只 / 现金 {ledger.cash:.2f}")


if __name__ == "__main__":
    main()
