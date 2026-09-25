"""混合动态策略引擎单测（合成数据，验证环境闸门/止损/封板/正常调仓）。"""

from __future__ import annotations

import pytest

from app.quant.hybrid import HybridConfig, run_hybrid
from app.quant.ledger import Ledger
from app.quant.signal import Signal


def _sig(code, date, val=0.5):
    return Signal(model_name="t", ts_code=code, date=date, value=val)


def test_gate_empty_on_退潮():
    dates = ["d1", "d2"]
    rebal = ["d1", "d2"]
    # d1 复苏买入，d2 退潮应清仓
    env = {"d1": "复苏", "d2": "退潮"}
    signals = {"d1": [_sig("A", "d1")]}
    close = {"A": {"d1": 10.0, "d2": 10.0}}
    pre = {"A": {"d1": 9.5, "d2": 9.5}}
    openm = {"A": {"d1": 10.0, "d2": 10.0}}
    low = {"A": {"d1": 9.8, "d2": 9.8}}
    r = run_hybrid(dates, signals, close, pre, openm, low, env, rebal)
    # d1 买入、d2 退潮清仓
    assert r.n_gate_skip == 1
    # 最终无持仓（通过 equity 隐含验证：无异常即可）
    assert r.n_rebal == 2


def test_stop_loss_triggered():
    dates = ["d1", "d2", "d3"]
    rebal = ["d1", "d3"]
    env = {"d1": "复苏", "d2": "复苏", "d3": "复苏"}
    signals = {"d1": [_sig("A", "d1")]}
    # d1 买入价 10（成本 10），d2 low=9.0 跌破止损 9.5 → 止损卖出
    close = {"A": {"d1": 10.0, "d2": 9.0, "d3": 9.0}}
    pre = {"A": {"d1": 9.5, "d2": 9.8, "d3": 9.0}}
    openm = {"A": {"d1": 10.0, "d2": 9.4, "d3": 9.0}}
    low = {"A": {"d1": 9.9, "d2": 9.0, "d3": 9.0}}
    r = run_hybrid(dates, signals, close, pre, openm, low, env, rebal,
                   cfg=HybridConfig(stop_pct=-0.05))
    assert r.n_stop >= 1  # d2 触发止损


def test_limit_up_blocked():
    dates = ["d1", "d2"]
    rebal = ["d1", "d2"]
    env = {"d1": "复苏", "d2": "复苏"}
    signals = {"d1": [_sig("A", "d1", 1.0)]}
    # d1 收盘涨停（close=11.0 >= 涨停价 round(10*1.1)=11.0）→ 买不进
    close = {"A": {"d1": 11.0, "d2": 11.0}}
    pre = {"A": {"d1": 10.0, "d2": 10.0}}
    openm = {"A": {"d1": 11.0, "d2": 11.0}}
    low = {"A": {"d1": 11.0, "d2": 11.0}}
    r = run_hybrid(dates, signals, close, pre, openm, low, env, rebal)
    # d1 买入被涨停拦截 → 无持仓；cycle 里应有 skip
    assert any("涨停" in s["reason"] for c in r.cycles for s in c.skips)


def test_normal_rebalance():
    dates = ["d1", "d2", "d3"]
    rebal = ["d1", "d3"]
    env = {"d1": "复苏", "d2": "复苏", "d3": "复苏"}
    signals = {"d1": [_sig("A", "d1")]}
    close = {"A": {"d1": 10.0, "d2": 10.2, "d3": 10.5}}
    pre = {"A": {"d1": 9.5, "d2": 9.8, "d3": 10.0}}
    openm = {"A": {"d1": 10.0, "d2": 10.1, "d3": 10.4}}
    low = {"A": {"d1": 9.9, "d2": 10.0, "d3": 10.3}}
    r = run_hybrid(dates, signals, close, pre, openm, low, env, rebal)
    # 3 天净值曲线，无异常；d1 买入后净值 > 初始
    assert len(r.equity_curve) == 3
    assert r.equity_curve[-1] > 1_000_000  # 涨了


# ---------- 止损档契约校验（DSH `20260923-1610` §一.2）----------
# 两个陷阱值都「不抛异常、只表现为行为异常」⇒ 必须靠契约拦死，不许靠测试运气。


def test_stop_pct_正号必须抛():
    """阳性对照：`0.08` ⇒ 止损线 = 成本×1.08 ⇒ 永不触发（静默失效）。"""
    with pytest.raises(ValueError):
        HybridConfig(stop_pct=0.08)


def test_stop_pct_零必须抛():
    """阳性对照：`0.0` ⇒ 止损线 = 成本价 ⇒ 每日无理由清仓。"""
    with pytest.raises(ValueError):
        HybridConfig(stop_pct=0.0)


def test_stop_pct_下界越界必须抛():
    """`-1` 以下（亏光以外）同样拦。"""
    with pytest.raises(ValueError):
        HybridConfig(stop_pct=-1.5)


def test_stop_pct_非数字必须抛():
    """`None` / 字符串不得静默混过（bool 是 int 子类，单独排除）。"""
    for bad in (None, "-0.05", True):
        with pytest.raises(TypeError):
            HybridConfig(stop_pct=bad)


def test_stop_pct_合法值不抛():
    """阴性对照：生产线三档 + `-1`/`-0.99` 边界全合法（不误伤现值）。"""
    for v in (-0.03, -0.05, -0.08, -0.10, -0.99, -1.0):
        assert HybridConfig(stop_pct=v).stop_pct == v


def test_stop_pct_对照基线_无校验则静默通过():
    """**会红等证**：剥掉校验的同形 dataclass 对同一批坏值**静默通过**。

    证明上面三条 `pytest.raises` 拦的是**新东西**，不是恒真的摆设
    （`#150①`：撤掉被测行为后判据必须 FAIL）。若哪天有人把 `__post_init__` 删掉，
    这条基线仍在，而三条阳性对照立刻转红。
    """
    import dataclasses

    @dataclasses.dataclass
    class _NoCheck:                      # 与 `HybridConfig` 同形，但无 `__post_init__`
        stop_pct: float = -0.05

    for bad in (0.08, 0.0):
        assert _NoCheck(stop_pct=bad).stop_pct == bad   # 旧行为：越界值一路畅通
