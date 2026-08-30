"""行业精选（按行业分类选股）单元测试。

验证"获胜潜质"条件集与过滤规则：
- 潜质条件全部合法（eval_condition 可识别，不抛异常）
- ST/退市/次新 过滤规则
- 潜质条件命中/不命中的判定（构造数据，不依赖真实数据源）
"""
from types import SimpleNamespace

from app.services.screener_service import (
    MIN_POTENTIAL_HITS,
    POTENTIAL_CONDITION_IDS,
    _is_st,
    eval_condition,
)


def make_kline(close=10.0, high=10.5, low=9.8, open_=10.0, trade_date="2026-08-14", pct_chg=1.0):
    return SimpleNamespace(close=close, high=high, low=low, open=open_, trade_date=trade_date, pct_chg=pct_chg)


def make_ind(
    ma5=10.5, ma10=10.2, ma20=10.0, ma60=9.5,
    macd_dif=0.3, macd_dea=0.2, macd=0.1,
    kdj_k=60.0, kdj_d=55.0, kdj_j=65.0,
    rsi14=55.0, vol_ratio=1.0,
):
    return SimpleNamespace(
        ma5=ma5, ma10=ma10, ma20=ma20, ma60=ma60,
        macd_dif=macd_dif, macd_dea=macd_dea, macd=macd,
        kdj_k=kdj_k, kdj_d=kdj_d, kdj_j=kdj_j,
        rsi14=rsi14, vol_ratio=vol_ratio,
    )


def build_env(klines=None, indicators=None):
    """构造 klines 序列 + indicators 映射（升序，最后一天为评估日）。"""
    if klines is None:
        dates = [f"2026-07-{i:02d}" for i in range(1, 28)]
        klines = [make_kline(trade_date=d) for d in dates]
    if indicators is None:
        indicators = {k.trade_date: make_ind() for k in klines}
    return klines, indicators


class TestPotentialConditionValidity:
    """潜质条件集全部为 eval_condition 支持的合法条件。"""

    def test_all_conditions_recognized(self):
        klines, indicators = build_env()
        for cid in POTENTIAL_CONDITION_IDS:
            # 不应抛异常（未知条件会返回 (False, "未知条件")）
            ok, desc = eval_condition(cid, klines, indicators)
            assert isinstance(ok, bool)
            assert isinstance(desc, str)
            assert "未知条件" not in desc, f"{cid} 未被 eval_condition 识别"

    def test_min_hits_threshold(self):
        # 质量门槛：至少 2 条潜质才进初选
        assert MIN_POTENTIAL_HITS == 2

    def test_no_speculative_factors(self):
        # 潜质集不含追高炒作因子（涨停/连板/超买）
        assert "limit_up" not in POTENTIAL_CONDITION_IDS
        assert "rsi_overbought" not in POTENTIAL_CONDITION_IDS


class TestStFilter:
    """ST/退市/新股首日 过滤（少亏优先，避免炒作高风险）。"""

    def test_st_excluded(self):
        assert _is_st("ST慧球")
        assert _is_st("*ST中安")
        assert _is_st("退市博元")

    def test_new_first_day_excluded(self):
        assert _is_st("N中芯")
        assert _is_st("C巨一")

    def test_normal_kept(self):
        assert not _is_st("贵州茅台")
        assert not _is_st("平安银行")
        assert not _is_st("宁德时代")


class TestPotentialHits:
    """潜质条件命中判定。"""

    def test_bullish_ma_hit(self):
        klines, indicators = build_env()
        indicators[klines[-1].trade_date] = make_ind(ma5=10.5, ma10=10.2, ma20=10.0, ma60=9.5)
        ok, _ = eval_condition("ma_bullish", klines, indicators)
        assert ok

    def test_bearish_ma_miss(self):
        klines, indicators = build_env()
        indicators[klines[-1].trade_date] = make_ind(ma5=9.0, ma10=9.5, ma20=10.0, ma60=10.5)
        ok, _ = eval_condition("ma_bullish", klines, indicators)
        assert not ok

    def test_above_ma20_hit(self):
        klines, indicators = build_env()
        klines[-1] = make_kline(close=12.0, trade_date=klines[-1].trade_date)
        ok, desc = eval_condition("price_above_ma20", klines, indicators)
        assert ok
        assert "站上MA20" in desc

    def test_volume_surge_hit(self):
        klines, indicators = build_env()
        indicators[klines[-1].trade_date] = make_ind(vol_ratio=3.0)
        ok, _ = eval_condition("volume_surge", klines, indicators)
        assert ok

    def test_breakout_60d_hit(self):
        # 构造 61 天序列，最后一天收盘创新高
        klines = [make_kline(close=10.0, high=10.5, trade_date=f"2026-05-{i:02d}") for i in range(1, 32)]
        klines += [make_kline(close=10.0, high=10.5, trade_date=f"2026-06-{i:02d}") for i in range(1, 31)]
        klines[-1] = make_kline(close=11.0, high=11.2, trade_date=klines[-1].trade_date)
        indicators = {k.trade_date: make_ind() for k in klines}
        ok, desc = eval_condition("breakout_60d", klines, indicators)
        assert ok
        assert "新高" in desc

    def test_too_short_series(self):
        klines = [make_kline(trade_date=f"2026-08-{i:02d}") for i in range(1, 10)]
        indicators = {k.trade_date: make_ind() for k in klines}
        ok, _ = eval_condition("ma_bullish", klines, indicators)
        assert not ok  # 数据不足 → 不命中
