# -*- coding: utf-8 -*-
"""三线达标线测试（判据 **v2**，2026-09-11 老大拍板）：

  - 短线：**取消「胜率≥50%」门槛**（`win_rate_target=None`），改绑 strict 环境闸门 + 盈亏比>1.5 + E(R)>0
    ⇒ `conditions_total = 2`，判据字符串见 `trading_style.LINE_TARGETS`
  - 波段 45% / 长线 40%：维持 v1 三条件（胜率 + 盈亏比>1.5 + E(R)>0）⇒ `conditions_total = 3`

严禁分线混用阈值；下游渲染一律用 `conditions_total`，**不许硬编码 /3**。
本文件 2026-09-12 由 Claude 按 v2 修订（原为 v1 时代断言，5 条陈旧红灯；
生产判据 `trading_style.evaluate_line` 未动 —— 修测试不修判据）。
"""
from app.services.trading_style import (
    CRITERIA_VERSION,
    LINE_TARGETS,
    evaluate_line,
    line_target,
)


def test_criteria_version_is_v2():
    """判据版本显式锁 v2：防有人悄悄回退 v1 而测试仍绿。"""
    assert CRITERIA_VERSION == "v2"
    assert LINE_TARGETS["short"]["gate"] == "strict"


def test_line_targets_per_line():
    # v2：短线不设胜率门槛（None = 该项从条件总数里剔除）
    assert LINE_TARGETS["short"]["win_rate_target"] is None
    assert LINE_TARGETS["mid"]["win_rate_target"] == 0.45
    assert LINE_TARGETS["long"]["win_rate_target"] == 0.40
    assert line_target("unknown")["win_rate_target"] == 0.45  # 未知线回退波段


def test_band47_passes_mid_fails_short():
    """豆包纠错案例（v2 口径）：波段 47% 过 45% 门槛；短线 47% 无门槛可比。

    v2 下短线的差异体现在 `win_rate_required=False` / `conditions_total=2`，
    而不是「47% 判不过」—— 短线判据不再看胜率。
    """
    mid = evaluate_line("mid", 47.0, 1.31, -0.03)
    assert mid["win_rate_ok"] is True
    assert mid["payoff_ok"] is False   # 1.31 < 1.5
    assert mid["er_ok"] is False       # -0.03 < 0
    assert mid["passed"] == 1
    assert mid["conditions_total"] == 3

    short = evaluate_line("short", 47.0, 1.31, -0.03)
    assert short["win_rate_ok"] is None          # v2：胜率项不参与判定
    assert short["win_rate_required"] is False
    assert short["conditions_total"] == 2
    assert short["passed"] == 0


def test_evaluate_line_all_pass():
    """短线全达标 = 2 项全过（无胜率项）；按 conditions_total 判定，勿硬编码 /3。"""
    ev = evaluate_line("short", 60.0, 2.0, 0.5)
    assert ev["conditions_total"] == 2
    assert ev["passed"] == 2
    assert ev["all_passed"] is True

    ev_mid = evaluate_line("mid", 60.0, 2.0, 0.5)
    assert ev_mid["conditions_total"] == 3
    assert ev_mid["passed"] == 3
    assert ev_mid["all_passed"] is True


def test_evaluate_line_none_guard():
    ev = evaluate_line("long", None, None, None)
    assert ev["passed"] == 0
    assert ev["all_passed"] is False


def test_evaluate_line_percent_input():
    """胜率 >1 视为百分数口径：58(%) 与 0.58 等价；盈亏比恒为比值。

    短线 v2 不看胜率 ⇒ 两种口径都只过 2 项，且必须相等。
    """
    a = evaluate_line("short", 58, 2.0, 1.2)
    b = evaluate_line("short", 0.58, 2.0, 1.2)
    assert a["passed"] == b["passed"] == 2


def test_line_progress_shape():
    from app.services.evolution_service import line_progress

    rows = line_progress()
    assert {r["line"] for r in rows} == {"short", "mid", "long"}
    for r in rows:
        t = r["targets"]
        # v2：短线 targets.win_rate_target = None（无门槛），其余线为 40/45
        if r["line"] == "short":
            assert t["win_rate_target"] is None
            assert t["conditions_total"] == 2
        else:
            assert t["win_rate_target"] in (45.0, 40.0)
            assert t["conditions_total"] == 3
        assert "insufficient" in r
