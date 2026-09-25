"""exit_rules 单测（2026-09-11 DSH 立）"""
import pytest

from app.services.exit_rules import LINE_STOP, adj, exit_return, summarize_exits


def _bars(n, o=100.0, h=101.0, l=99.0, c=100.0):
    return [o] * n, [h] * n, [l] * n, [c] * n


def test_time_exit_uses_close():
    o, h, l, c = _bars(5, h=101.0, l=99.0, c=102.0)
    r = exit_return(100.0, o, h, l, c, stop_pct=-0.05, hold=5, cost=0.0)
    assert r.exit_reason == "time" and r.stop_triggered is False
    assert r.gross_ret == pytest.approx(0.02)
    assert r.days_held == 5


def test_stop_triggers_on_intraday_low_and_uses_conservative_price():
    # 第 2 天日内最低跌破 −5%，开盘价高于止损价 → 按止损价成交（保守取 min(open, stop)）
    o = [100.0, 100.0, 100.0]
    h = [101.0, 100.0, 100.0]
    l = [99.0, 94.0, 99.0]
    c = [100.0, 95.0, 100.0]
    r = exit_return(100.0, o, h, l, c, stop_pct=-0.05, hold=3, cost=0.0)
    assert r.exit_reason == "stop" and r.stop_triggered is True
    assert r.gross_ret == pytest.approx(-0.05)      # min(100, 95) = 95 → −5%
    assert r.days_held == 2


def test_stop_gap_down_uses_open_if_worse():
    o = [100.0, 90.0]
    h = [101.0, 92.0]
    l = [99.0, 85.0]
    c = [100.0, 88.0]
    r = exit_return(100.0, o, h, l, c, stop_pct=-0.05, hold=2, cost=0.0)
    assert r.gross_ret == pytest.approx(-0.10)      # 跳空低开 → 按开盘 90 成交（比止损价更差）


def test_take_profit_disabled_by_default_same_day_prefers_stop():
    # 同日同时触及止损与止盈 → 保守取止损
    o = [100.0]
    h = [120.0]
    l = [90.0]
    c = [110.0]
    r = exit_return(100.0, o, h, l, c, stop_pct=-0.05, hold=1, cost=0.0, take_profit_pct=0.10)
    assert r.exit_reason == "stop"


def test_adj_factor_prevents_false_stop():
    """除权日：未复权会把"价格下降"误判为止损；后复权则不应触发。"""
    # 次日 10 送 10：价格从 100 → 52，持仓日复权因子 2.0（买入日因子 1.0）
    o = [52.0]; h = [53.0]; l = [51.0]; c = [52.0]
    raw = exit_return(100.0, o, h, l, c, adj_factors=None, stop_pct=-0.05, hold=1, cost=0.0)
    adjd = exit_return(100.0, o, h, l, c, adj_factors=[2.0], entry_adj_factor=1.0,
                       stop_pct=-0.05, hold=1, cost=0.0)
    assert raw.stop_triggered is True, "未复权应误判为止损"
    assert adjd.stop_triggered is False, "后复权不应触发止损"
    assert adjd.gross_ret == pytest.approx(0.04)      # (52×2) / (100×1) − 1 = +4%


def test_entry_adj_factor_basis_is_explicit():
    """复权基准必须显式正确：若把持仓日因子误当买入日因子（entry_adj_factor=2.0），
    收益会被算成 −48%（这正是 2026-09-11 DSH 单测抓到的原始 bug 形态）。"""
    o = [52.0]; h = [53.0]; l = [51.0]; c = [52.0]
    wrong_basis = exit_return(100.0, o, h, l, c, adj_factors=[2.0], entry_adj_factor=2.0,
                              stop_pct=-0.05, hold=1, cost=0.0)
    right_basis = exit_return(100.0, o, h, l, c, adj_factors=[2.0], entry_adj_factor=1.0,
                              stop_pct=-0.05, hold=1, cost=0.0)
    assert wrong_basis.gross_ret < -0.4, "错误基准应算出巨额假亏损"
    assert right_basis.gross_ret == pytest.approx(0.04), "正确基准应得 +4%"
    # 缺省口径：entry_adj_factor 缺省 = 1.0（等同"假设买入日无除权"）
    default = exit_return(100.0, o, h, l, c, adj_factors=None, stop_pct=-0.05, hold=1, cost=0.0)
    assert default.gross_ret == pytest.approx(-0.48)


def test_line_stop_table():
    assert LINE_STOP["short"] == -0.08 and LINE_STOP["mid"] == -0.05 and LINE_STOP["long"] == -0.03


def test_summarize_exits_metrics():
    s = summarize_exits([0.05, 0.10, -0.05, -0.03, 0.02])
    assert s["n"] == 5
    assert s["win_rate"] == pytest.approx(60.0)
    assert s["payoff"] == pytest.approx((0.17 / 3) / (0.08 / 2))
    assert s["er"] == pytest.approx(100 * 0.09 / 5)
    assert summarize_exits([])["n"] == 0


def test_cost_applied_every_trade():
    r = exit_return(100.0, *_bars(5, c=100.0), stop_pct=-0.05, hold=5, cost=0.002)
    assert r.gross_ret == pytest.approx(0.0)
    assert r.exit_ret == pytest.approx(-0.002)
