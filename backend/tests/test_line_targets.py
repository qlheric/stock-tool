# -*- coding: utf-8 -*-
"""三线达标线测试（进化理想 Q1，2026-09-01 拍板）：
分线阈值 短线50%/波段45%/长线40% + 盈亏比>1.5 + E(R)>0，严禁混用。
"""
from app.services.trading_style import LINE_TARGETS, evaluate_line, line_target


def test_line_targets_per_line():
    assert LINE_TARGETS["short"]["win_rate_target"] == 0.50
    assert LINE_TARGETS["mid"]["win_rate_target"] == 0.45
    assert LINE_TARGETS["long"]["win_rate_target"] == 0.40
    assert line_target("unknown")["win_rate_target"] == 0.45  # 未知线回退波段


def test_band47_passes_mid_fails_short():
    """豆包纠错案例：波段 47% 按 45% 通过；同值按短线 50% 不通过。"""
    mid = evaluate_line("mid", 47.0, 1.31, -0.03)
    assert mid["win_rate_ok"] is True
    assert mid["payoff_ok"] is False   # 1.31 < 1.5
    assert mid["er_ok"] is False       # -0.03 < 0
    assert mid["passed"] == 1
    short = evaluate_line("short", 47.0, 1.31, -0.03)
    assert short["win_rate_ok"] is False


def test_evaluate_line_all_pass():
    ev = evaluate_line("short", 60.0, 2.0, 0.5)
    assert ev["all_passed"] is True
    assert ev["passed"] == 3


def test_evaluate_line_none_guard():
    ev = evaluate_line("long", None, None, None)
    assert ev["passed"] == 0
    assert ev["all_passed"] is False


def test_evaluate_line_percent_input():
    """胜率 >1 视为百分数口径：58(%) 与 0.58 等价；盈亏比恒为比值。"""
    a = evaluate_line("short", 58, 2.0, 1.2)
    b = evaluate_line("short", 0.58, 2.0, 1.2)
    assert a["passed"] == b["passed"] == 3


def test_line_progress_shape():
    from app.services.evolution_service import line_progress

    rows = line_progress()
    assert {r["line"] for r in rows} == {"short", "mid", "long"}
    for r in rows:
        assert r["targets"]["win_rate_target"] in (50.0, 45.0, 40.0)
        assert "insufficient" in r
