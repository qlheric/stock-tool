"""回测引擎单元测试：验证统计计算与模拟逻辑。"""
import numpy as np
import pytest

from app.services.backtest_service import _compute_stats


class _K:
    def __init__(self, date, close):
        self.trade_date = date
        self.close = close


class TestStats:
    def _make_equity(self):
        """构造 equity 曲线：1.0 -> 1.2 -> 0.9 -> 1.1"""
        return [
            ("2024-01-01", 1.0),
            ("2024-01-02", 1.2),
            ("2024-01-03", 0.9),
            ("2024-01-04", 1.1),
        ]

    def _make_trades(self):
        return [
            {"pnl_pct": 10.0},  # win
            {"pnl_pct": -5.0},  # loss
            {"pnl_pct": 8.0},   # win
            {"pnl_pct": -3.0},  # loss
        ]

    def test_win_rate(self):
        klines = [_K(f"2024-01-{i:02d}", 10) for i in range(1, 11)]
        stats = _compute_stats(klines, self._make_trades(), self._make_equity(), [])
        assert stats["trade_count"] == 4
        assert stats["win_rate"] == 50.0  # 2/4
        assert stats["avg_win"] == 9.0  # (10+8)/2
        assert stats["avg_loss"] == 4.0  # (5+3)/2

    def test_max_drawdown(self):
        """峰值 1.2 -> 谷值 0.9：回撤 = (1.2-0.9)/1.2 = 25%"""
        klines = [_K(f"2024-01-{i:02d}", 10) for i in range(1, 11)]
        stats = _compute_stats(klines, [], self._make_equity(), [])
        assert stats["max_drawdown"] == pytest.approx(25.0, abs=0.1)

    def test_total_return(self):
        """终值 1.1，初始 1.0 -> +10%"""
        klines = [_K(f"2024-01-{i:02d}", 10) for i in range(1, 11)]
        stats = _compute_stats(klines, [], self._make_equity(), [])
        assert stats["total_return"] == pytest.approx(10.0, abs=0.1)

    def test_profit_factor(self):
        """盈利总和 18 / 亏损总和 8 = 2.25"""
        klines = [_K(f"2024-01-{i:02d}", 10) for i in range(1, 11)]
        stats = _compute_stats(klines, self._make_trades(), [], [])
        assert stats["profit_factor"] == pytest.approx(2.25, abs=0.01)

    def test_empty_trades(self):
        klines = [_K(f"2024-01-{i:02d}", 10) for i in range(1, 11)]
        stats = _compute_stats(klines, [], self._make_equity(), [])
        assert stats["trade_count"] == 0
        assert stats["win_rate"] == 0.0
