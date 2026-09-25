"""regime_service 单测（2026-09-11 DSH 立）

覆盖：四态判定纯函数 / 滚动分位反前视 / 全样本对照版 / 仓位系数 / 边界。
"""
import datetime as dt

import pytest

from app.services.regime_service import (
    DailyMarketStat,
    STATE_CLIMAX,
    STATE_EBB,
    STATE_ICE,
    STATE_RECOVER,
    allow_new_positions,
    full_sample_regime_series,
    limit_pct,
    position_scale,
    rolling_regime_series,
    state_from,
)


def _mk(date, lu, adv, dec):
    return DailyMarketStat(trade_date=date, limit_up=lu, adv=adv, dec=dec)


def test_limit_pct_by_board():
    assert limit_pct("300001.SZ") == 19.5
    assert limit_pct("688001.SH") == 19.5
    assert limit_pct("301001.SZ") == 19.5
    assert limit_pct("600000.SH") == 9.8
    assert limit_pct("000001.SZ") == 9.8


def test_state_from_four_states():
    # 涨跌家数比 ≥1 → 高潮 / 复苏
    assert state_from(limit_up=90, adv_dec=1.5, p25=44, p75=79) == STATE_CLIMAX
    assert state_from(limit_up=50, adv_dec=1.2, p25=44, p75=79) == STATE_RECOVER
    # 涨跌家数比 <1 → 冰点 / 退潮
    assert state_from(limit_up=20, adv_dec=0.4, p25=44, p75=79) == STATE_ICE
    assert state_from(limit_up=60, adv_dec=0.6, p25=44, p75=79) == STATE_EBB


def test_position_scale_modes():
    assert position_scale(STATE_ICE, "strict") == 0.0
    assert position_scale(STATE_EBB, "strict") == 0.0
    assert position_scale(STATE_RECOVER, "strict") == 1.0
    assert position_scale(STATE_CLIMAX, "strict") == 1.0
    # ice_only 模式：退潮放行
    assert position_scale(STATE_EBB, "ice_only") == 1.0
    assert position_scale(STATE_ICE, "ice_only") == 0.0
    # off 模式：全放行
    assert all(position_scale(s, "off") == 1.0 for s in (STATE_ICE, STATE_EBB, STATE_RECOVER, STATE_CLIMAX))
    # 样本不足（state=None）→ 保守放行
    assert position_scale(None, "strict") == 1.0
    assert allow_new_positions(None, "strict") is True
    assert allow_new_positions(STATE_ICE, "strict") is False
    with pytest.raises(ValueError):
        position_scale(STATE_ICE, "unknown-mode")


def test_rolling_uses_only_past_and_present():
    """核心反前视断言：第 t 日的分位只由 [t-window+1, t] 决定——篡改未来数据不得改变历史判定。"""
    base = [_mk("2026-01-%02d" % (i + 1), lu=40 + i, adv=100, dec=100) for i in range(20)]
    series = rolling_regime_series(base, window=10, min_periods=5)

    # 追加一段"未来暴涨"数据 → 历史判定（前缀）必须逐字不变
    mutated = base + [_mk("2026-02-%02d" % (i + 1), lu=500, adv=900, dec=10) for i in range(10)]
    series2 = rolling_regime_series(mutated, window=10, min_periods=5)
    hist1 = [{k: v for k, v in r.items() if k != "window_n"} for r in series]
    hist2 = [{k: v for k, v in r.items() if k != "window_n"} for r in series2[:len(series)]]
    assert hist1 == hist2, "滚动分位被未来数据污染（前视泄漏）"


def test_full_sample_version_differs_on_tail():
    """全样本版会被尾部数据影响（这正是它不能用于实盘的原因）。"""
    base = [_mk("2026-01-%02d" % (i + 1), lu=40 + i, adv=100, dec=100) for i in range(20)]
    mutated = base + [_mk("2026-02-%02d" % (i + 1), lu=500, adv=900, dec=10) for i in range(10)]
    f1 = full_sample_regime_series(base)
    f2 = full_sample_regime_series(mutated)
    assert [r["state"] for r in f1] != [r["state"] for r in f2[:len(f1)]], "全样本版未受尾部影响（用例失效）"


def test_insufficient_window_returns_none_state():
    stats = [_mk("2026-01-%02d" % (i + 1), lu=50, adv=100, dec=100) for i in range(10)]
    series = rolling_regime_series(stats, window=250, min_periods=60)
    assert all(r["state"] is None for r in series)
    assert all(position_scale(r["state"], "strict") == 1.0 for r in series)


def test_zero_down_stocks_adv_dec_infinity():
    """下跌家数=0 → adv_dec=inf → 视作 ≥1（高潮/复苏分支），不得除零。"""
    assert state_from(limit_up=100, adv_dec=float("inf"), p25=44, p75=79) == STATE_CLIMAX
