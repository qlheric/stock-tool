"""D8③ 波动率目标 + T+1 约束测试（2026-08-30）。"""
from app.services.market_environment_service import judge_environment
from app.services.position_service import kelly_fraction, suggest_position


def _base_args():
    return dict(win_rate=0.55, avg_win=5.0, avg_loss=3.0, samples=20)


def test_no_vol_no_change():
    """无波动率参数时行为与旧版一致（向后兼容）。"""
    r = suggest_position(**_base_args())
    assert "vol_note" in r and r["vol_note"] == ""
    assert r["position_pct"] > 0


def test_high_vol_reduces_position():
    a = suggest_position(**_base_args())
    b = suggest_position(**_base_args(), market_vol=5.0)  # 波动 5% > 目标 2%
    assert b["position_pct"] < a["position_pct"]
    assert "波动率目标" in b["vol_note"]


def test_low_vol_no_reduction():
    a = suggest_position(**_base_args())
    b = suggest_position(**_base_args(), market_vol=1.0)  # 波动 1% < 目标 2%
    assert b["position_pct"] == a["position_pct"]
    assert b["vol_note"] == ""


def test_near_limit_up_halves_and_notes():
    a = suggest_position(**_base_args())
    b = suggest_position(**_base_args(), pct_chg=9.7, limit_pct=10.0)
    assert b["position_pct"] <= round(a["position_pct"] / 2 + 0.2, 1)
    assert "涨停" in b["t1_note"] and "减半" in b["t1_note"]


def test_not_near_limit_no_t1_note():
    b = suggest_position(**_base_args(), pct_chg=5.0, limit_pct=10.0)
    assert b["t1_note"] == ""


def test_kelly_negative():
    assert kelly_fraction(0.3, 1.0, 1.0) < 0


def test_judge_environment_realized_vol():
    # 平稳序列 → 波动≈0
    closes = [10.0] * 40
    r = judge_environment(closes, None)
    assert r["realized_vol"] == 0.0
    # 波动序列 → 波动 > 0
    closes2 = [10.0 + (1.0 if i % 2 == 0 else 0.0) for i in range(40)]
    r2 = judge_environment(closes2, None)
    assert r2["realized_vol"] is not None and r2["realized_vol"] > 0
