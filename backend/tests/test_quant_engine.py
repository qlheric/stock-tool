"""量化引擎主循环 + 绩效指标单测（含阳性对照）。"""

from __future__ import annotations

import pytest

from app.quant import metrics as met
from app.quant.engine import run_cycle
from app.quant.ledger import Ledger
from app.quant.signal import Signal, from_confidence


def _sig(code, val):
    return from_confidence("test", code, "2026-09-22", direction=1 if val > 0 else -1,
                           confidence=abs(val) * 100)


# ---------- metrics ----------

def test_metrics_basic():
    eq = [1.0, 1.1, 1.05, 1.2]  # 涨 10%、跌 4.5%、涨 14.3%
    m = met.compute_metrics(eq, trade_pnls=[0.10, -0.05, 0.15])
    assert m["total_return"] == pytest.approx(0.20)
    assert m["max_drawdown"] == pytest.approx(0.05 / 1.1, rel=1e-6)  # 峰值 1.1 → 谷 1.05，差 0.05
    assert m["win_rate"] == pytest.approx(2 / 3)
    assert m["profit_loss_ratio"] == pytest.approx(0.125 / 0.05, rel=1e-6)  # (0.10+0.15)/2 / 0.05


def test_metrics_no_trades():
    m = met.compute_metrics([1.0, 1.1, 1.2])
    assert "win_rate" not in m
    assert m["sharpe"] is not None


def test_metrics_empty():
    m = met.compute_metrics([1.0])
    assert m["n_periods"] == 0
    assert m["total_return"] == 0.0  # 单点净值，收益 0


def test_max_drawdown_flat():
    assert met.max_drawdown([1.0, 1.0, 1.0]) == 0.0


# ---------- engine ----------

def test_run_cycle_full_flow():
    led = Ledger(1_000_000)
    sigs = [_sig("600519.SH", 0.6), _sig("000001.SZ", 0.4)]
    prices = {"600519.SH": 10.0, "000001.SZ": 20.0}
    pre = {"600519.SH": 9.5, "000001.SZ": 19.0}
    rec = run_cycle("2026-09-22", sigs, prices, pre, led)
    assert rec.equity > 0
    assert led.qty("600519.SH") > 0  # 建仓
    assert led.qty("000001.SZ") > 0
    assert len(rec.fills) >= 2


def test_run_cycle_limit_up_skip():
    led = Ledger(1_000_000)
    sigs = [_sig("600519.SH", 1.0)]  # 强烈看多
    prices = {"600519.SH": 11.00}   # 昨收 10.0，涨停价 11.0 ⇒ 封板买不进
    pre = {"600519.SH": 10.0}
    rec = run_cycle("2026-09-22", sigs, prices, pre, led)
    assert led.qty("600519.SH") == 0  # 没买进
    assert any("涨停" in s["reason"] for s in rec.skips)  # 留痕


def test_run_cycle_missing_price_raises():
    led = Ledger(1_000_000)
    led.buy("OLD.SZ", 1000, 10.0, "2026-09-20")
    sigs = []  # 无新信号
    prices = {}  # 缺持仓价
    with pytest.raises(Exception):
        run_cycle("2026-09-21", sigs, prices, {}, led)


def test_run_cycle_clamps_recorded():
    led = Ledger(1_000_000)
    # 5 只等权看多 ⇒ 每只归一化权重 20% > 10%，会被 per-name cap 钳到 10%
    sigs = [_sig(f"00{i:04d}.SZ", 0.9) for i in range(5)]
    prices = {f"00{i:04d}.SZ": 10.0 for i in range(5)}
    pre = {f"00{i:04d}.SZ": 9.0 for i in range(5)}
    rec = run_cycle("2026-09-22", sigs, prices, pre, led)
    assert any(c["kind"] == "per_name" for c in rec.clamps)
