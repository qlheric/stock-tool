"""信号融合引擎单元测试：验证加权计算、方向判定、乘数、价位。"""
import pytest

from app.signals.dimensions import evaluate_fundamental
from app.signals.fusion import fuse
from app.signals.price_levels import calc_price_levels


class TestFusion:
    def test_strong_buy(self):
        """技术+资金同向强多 -> 买入且置信度高。"""
        dims = {
            "technical": {"score": 60, "signals": [{"name": "金叉", "desc": "", "points": 20}]},
            "fund": {"score": 40, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": 30, "signals": []},
            "market": {"score": 20, "signals": []},
        }
        r = fuse(dims)
        assert r["direction"] == "buy"
        assert r["score"] > 20
        assert r["confidence"] in ("强", "中")

    def test_strong_sell(self):
        dims = {
            "technical": {"score": -50, "signals": []},
            "fund": {"score": -40, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": -30, "signals": []},
            "market": {"score": 0, "signals": []},
        }
        r = fuse(dims)
        assert r["direction"] == "sell"
        assert r["score"] < -20

    def test_hold_in_middle(self):
        dims = {
            "technical": {"score": 5, "signals": []},
            "fund": {"score": 5, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": 0, "signals": []},
            "market": {"score": 0, "signals": []},
        }
        r = fuse(dims)
        assert r["direction"] == "hold"

    def test_market_multiplier_offensive(self):
        """进攻市（温度>=70）放大买入信号。"""
        dims = {
            "technical": {"score": 40, "signals": []},
            "fund": {"score": 40, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": 0, "signals": []},
            "market": {"score": 0, "signals": []},
        }
        normal = fuse(dims, market_temp=50)
        offensive = fuse(dims, market_temp=75)
        assert offensive["score"] == pytest.approx(normal["score"] * 1.2, abs=0.1)
        assert offensive["multiplier"] == 1.2

    def test_market_multiplier_defensive(self):
        dims = {
            "technical": {"score": 40, "signals": []},
            "fund": {"score": 40, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": 0, "signals": []},
            "market": {"score": 0, "signals": []},
        }
        defensive = fuse(dims, market_temp=25)
        assert defensive["multiplier"] == 0.8

    def test_weight_normalization(self):
        """无信号维度不稀释（news 0 分且无信号时其余维度权重归一化）。"""
        dims = {
            "technical": {"score": 100, "signals": [{"name": "x", "desc": "", "points": 100}]},
            "fund": {"score": 0, "signals": []},
            "news": {"score": 0, "signals": []},
            "futures": {"score": 0, "signals": []},
            "market": {"score": 0, "signals": []},
        }
        r = fuse(dims)
        assert r["direction"] == "buy"
        assert r["score"] == pytest.approx(100.0)  # 只有技术面 -> 满分


class TestPriceLevels:
    def _make_klines(self):
        class K:
            def __init__(self, date, o, h, l, c):
                self.trade_date, self.open, self.high, self.low, self.close = date, o, h, l, c

        # 60 天上涨行情 10 -> 20
        klines = []
        for i in range(60):
            c = 10 + i * (10 / 60)
            klines.append(K(f"2024-01-{i+1:02d}", c, c + 0.3, c - 0.3, c))
        return klines

    class Ind:
        boll_upper = 20.5
        boll_lower = 19.0
        ma20 = 19.6
        ma60 = 18.0
        atr = 0.5

    def test_levels_structure(self):
        klines = self._make_klines()
        r = calc_price_levels(klines, self.Ind())
        assert len(r["entry"]) == 2
        assert r["entry"][0] <= r["entry"][1]
        assert r["stop"] < r["entry"][0]
        assert len(r["targets"]) == 2
        assert r["targets"][0] > r["entry"][1]
        assert r["support"] < r["resistance"]
        assert r["ratio"] is None or r["ratio"] > 0

    def test_levels_insufficient(self):
        r = calc_price_levels(self._make_klines()[:5], None)
        assert r["entry"] == []


class TestFundamental:
    def test_growth_stock(self):
        """高增长+低估值 -> 正面。"""
        fin = [{"profit_yoy": 25.0, "roe": 15.0}]
        val = {"pe_ttm": {"value": 12.0}, "pb": {"value": 1.5}}
        r = evaluate_fundamental(fin, val)
        assert r["score"] > 0
        assert any("净利增长" in s["name"] for s in r["signals"])
        assert any("低估" in s["name"] for s in r["signals"])

    def test_declining_stock(self):
        """净利下滑+高估值 -> 负面。"""
        fin = [{"profit_yoy": -20.0, "roe": 4.0}]
        val = {"pe_ttm": {"value": 60.0}, "pb": {"value": 6.0}}
        r = evaluate_fundamental(fin, val)
        assert r["score"] < 0
        assert any("净利下滑" in s["name"] for s in r["signals"])

    def test_no_data(self):
        """无数据 -> 中性。"""
        r = evaluate_fundamental([], {})
        assert r["score"] == 0
