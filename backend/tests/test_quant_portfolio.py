"""量化引擎组合构建 + 执行单测（含阳性对照）。"""

from __future__ import annotations

import pytest

from app.quant.signal import Signal, abstain
from app.quant import construction as con
from app.quant import execution as exe
from app.quant.ledger import Ledger


def _sig(model, code, val, **meta):
    return Signal(model_name=model, ts_code=code, date="2026-09-22", value=val, metadata=meta)


# ---------- blend_signals ----------

def test_blend_weighted_average():
    sigs = [
        _sig("morning", "600519.SH", 0.6),
        _sig("tail", "600519.SH", 0.4),
    ]
    conv = con.blend_signals(sigs)
    assert conv["600519.SH"] == pytest.approx(0.5)  # 等权 (0.6+0.4)/2


def test_blend_strategy_weights():
    sigs = [
        _sig("morning", "600519.SH", 0.6),
        _sig("tail", "600519.SH", 0.2),
    ]
    conv = con.blend_signals(sigs, strategy_weights={"morning": 3.0, "tail": 1.0})
    # (3*0.6 + 1*0.2)/4 = 2.0/4 = 0.5
    assert conv["600519.SH"] == pytest.approx(0.5)


def test_blend_abstain_excluded_from_both():
    sigs = [
        _sig("morning", "600519.SH", 0.6),
        abstain("tail", "600519.SH", "2026-09-22", reason="解析失败"),
    ]
    conv = con.blend_signals(sigs)
    # abstained 剔除后只剩 morning 0.6，分母=1 ⇒ 0.6（不是 (0.6+0)/2=0.3）
    assert conv["600519.SH"] == pytest.approx(0.6)


def test_blend_all_abstain_no_conviction():
    sigs = [abstain("morning", "600519.SH", "2026-09-22", reason="x")]
    conv = con.blend_signals(sigs)
    assert "600519.SH" not in conv  # 无观点 ⇒ 不建仓


# ---------- target_weights ----------

def test_target_weights_only_long():
    conv = {"A": 0.6, "B": -0.4, "C": 0.2}
    w = con.target_weights(conv)
    assert "B" not in w  # 负 conviction ⇒ 0（A股不做空）
    total = w["A"] + w["C"]
    assert total == pytest.approx(1.0)


def test_target_weights_all_negative_empty():
    assert con.target_weights({"A": -0.5, "B": -0.3}) == {}


# ---------- apply_limits ----------

def test_per_name_cap():
    w = {"A": 0.30, "B": 0.05}
    out, clamps = con.apply_limits(w, max_position_pct=0.10, max_gross_exposure=0.95)
    assert out["A"] == pytest.approx(0.10)  # 钳到 cap
    assert any(c.kind == "per_name" and c.ts_code == "A" for c in clamps)


def test_gross_cap_scales_down():
    # 三票各 0.05，总 0.15，但 gross 上限设 0.09 ⇒ 等比收缩到 0.6
    w = {"A": 0.05, "B": 0.05, "C": 0.05}
    out, clamps = con.apply_limits(w, max_position_pct=0.10, max_gross_exposure=0.09)
    assert sum(out.values()) == pytest.approx(0.09)
    assert any(c.kind == "gross" for c in clamps)


# ---------- build_orders ----------

def test_build_orders_sell_first_then_buy():
    led = Ledger(1_000_000)
    led.buy("OLD.SZ", 1000, 10.0, "2026-09-20")
    target = {"NEW.SH": 0.5, "OLD.SZ": 0.0}  # 清 OLD，建 NEW
    prices = {"NEW.SH": 20.0, "OLD.SZ": 10.0}
    orders = exe.build_orders(target, led, prices, equity=1_000_000)
    assert orders[0].side == "sell" and orders[0].ts_code == "OLD.SZ"  # 先卖
    assert orders[1].side == "buy" and orders[1].ts_code == "NEW.SH"   # 后买


def test_build_orders_round_lot():
    led = Ledger(1_000_000)
    target = {"NEW.SH": 1.0}  # 100% 仓位
    prices = {"NEW.SH": 30.0}
    orders = exe.build_orders(target, led, prices, equity=1_000_000)
    qty = orders[0].qty
    assert qty % 100 == 0  # 整手
    assert qty == 33300  # floor(1000000/30)=33333 → 整手 33300


def test_build_orders_missing_price_skip():
    led = Ledger(1_000_000)
    led.buy("OLD.SZ", 1000, 10.0, "2026-09-20")
    target = {"OLD.SZ": 0.0, "NEW.SH": 0.5}
    prices = {"NEW.SH": 20.0}  # OLD 缺价
    orders = exe.build_orders(target, led, prices, equity=1_000_000)
    # OLD 缺价不清仓；NEW 正常建仓
    assert all(o.ts_code != "OLD.SZ" for o in orders)
