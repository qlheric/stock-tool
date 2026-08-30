"""核心选股逻辑单元测试：评分/过滤/融合/次新股/胜率统计。

这些是早盘宝/盘尾宝/选股器/微龙战法的核心逻辑，此前零覆盖。
用构造的输入验证边界条件，不依赖真实数据源。
"""

import pytest

from app.services.morning_service import _fund_trend_ok, _score_one, BidScore


def make_spot(**overrides):
    """构造一个快照样本（腾讯快照字段）。"""
    base = {
        "symbol": "600519",
        "name": "测试股",
        "price": 100.0,
        "pct_chg": 2.0,
        "change": 2.0,
        "volume_ratio": 2.0,
        "turnover_rate": 5.0,
        "amount": 5000000,  # 万元
        "pe_ttm": 25.0,
        "main_net_inflow": 5000,  # 万元
        "main_net_5d": 20000,  # 万元
        "pct_5d": 5.0,
        "pct_20d": 10.0,
        "pct_60d": 20.0,
        "total_mv": 80.0,
        "float_mv": 60.0,
    }
    base.update(overrides)
    return base


class TestMorningFundTrend:
    """资金+趋势硬过滤（对齐外部名单 100% 主力流入共性）。"""

    def test_fund_outflow_rejected(self):
        """5日主力净流出 → 淘汰。"""
        r = _score_one(make_spot(main_net_5d=-1000))
        assert r is not None
        assert not _fund_trend_ok(r)

    def test_fund_inflow_up_accepted(self):
        """5日主力流入 + 5日上涨 → 资金启动型，通过。"""
        r = _score_one(make_spot(main_net_5d=20000, pct_5d=5.0))
        assert r is not None
        assert _fund_trend_ok(r)

    def test_fund_big_inflow_pullback_accepted(self):
        """5日主力大幅流入(≥1亿) + 5日回调 → 资金吸筹型，通过。"""
        r = _score_one(make_spot(main_net_5d=20000, pct_5d=-3.0))
        assert r is not None
        assert _fund_trend_ok(r)

    def test_small_inflow_pullback_rejected(self):
        """5日主力流入不足1亿 + 5日下跌 → 淘汰。"""
        r = _score_one(make_spot(main_net_5d=3000, pct_5d=-3.0))
        assert r is not None
        assert not _fund_trend_ok(r)


class TestMorningScore:
    """早盘宝单股评分。"""

    def test_limit_down_rejected(self):
        """跌停股直接淘汰（返回 None）。"""
        r = _score_one(make_spot(pct_chg=-9.95))
        assert r is None

    def test_no_price_rejected(self):
        """无价格（停牌）淘汰。"""
        r = _score_one(make_spot(price=None))
        assert r is None

    def test_strong_stock_high_score(self):
        """量比+高开+主力流入+5日启动+中小市值 → 高分。"""
        r = _score_one(
            make_spot(
                volume_ratio=3.5,
                pct_chg=3.0,
                main_net_inflow=30000,
                main_net_5d=20000,
                pct_5d=10.0,
                pct_20d=15.0,
                total_mv=80.0,
            )
        )
        assert r is not None
        assert r.score >= 60  # 强势股应高分

    def test_weak_stock_low_score(self):
        """弱势股（低量比+下跌+主力流出）→ 低分。"""
        r = _score_one(
            make_spot(
                volume_ratio=0.3,
                pct_chg=-3.0,
                main_net_inflow=-2000,
                main_net_5d=-5000,
                pct_5d=-5.0,
            )
        )
        assert r is not None
        assert r.score < 40


class TestScreenerNewStockFilter:
    """次新股过滤（指标历史条数）。"""

    def test_new_stock_symbols_returns_set(self):
        from app.utils.listing import new_stock_symbols

        result = new_stock_symbols(60)
        assert isinstance(result, set)


class TestRefineWhyPick:
    """为什么选它逻辑链生成。"""

    def test_why_pick_structure(self):
        from app.services.refine_service import _build_why

        c = {"hits": ["均线多头", "站上MA20"]}
        signal = {"direction": "buy", "score": 20.0, "confidence": "强"}
        resonance = {"level": 5, "label": "主升共振"}
        why = _build_why(c, signal, resonance, "主升共振")
        assert isinstance(why, list)
        assert len(why) >= 3
        assert any("入选触发" in w for w in why)
        assert any("偏多" in w for w in why)


class TestBacktestLimit:
    """回测涨跌停判断。"""

    def test_limit_pct_main_board(self):
        from app.services.backtest_service import _limit_pct

        assert _limit_pct("600519") == pytest.approx(0.10)
        assert _limit_pct("000001") == pytest.approx(0.10)

    def test_limit_pct_gem_star(self):
        from app.services.backtest_service import _limit_pct

        assert _limit_pct("300750") == pytest.approx(0.20)
        assert _limit_pct("688981") == pytest.approx(0.20)

    def test_limit_pct_bse(self):
        from app.services.backtest_service import _limit_pct

        assert _limit_pct("8xxxxx") == pytest.approx(0.30)
