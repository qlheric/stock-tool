"""回测引擎单元测试：验证统计计算与模拟逻辑。"""
from pathlib import Path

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


class TestCostPathInvariant:
    """源码级不变量：所有成交价路径都必须含滑点项。

    立据：2026-10-02 DSH 派单 20261002-2210 · Q7 —— 期末平仓
    `backtest_service.py:243` 写成 `sell_price = last_close * (1 - fee_rate)`，
    而同文件 `:206` 卖出路径写的是 `* (1 - fee_rate - SLIPPAGE)`
    ⇒ 期末仍持仓的策略卖出价被系统性高估 0.1%（收益偏乐观）。
    本断言瞄准该 bug 族「只在部分路径乘成本」，而非单点：
    任一条 `sell_price =` / `buy_price =` 路径漏 SLIPPAGE 即红。
    """

    SRC = Path(__file__).resolve().parents[1] / "app" / "services" / "backtest_service.py"

    def test_all_price_paths_include_slippage(self):
        offenders = []
        lines = self.SRC.read_text(encoding="utf-8").splitlines()
        for lineno, raw in enumerate(lines, 1):
            stmt = raw.strip()
            if stmt.startswith(("sell_price =", "buy_price =")) and "SLIPPAGE" not in stmt:
                offenders.append(f"{self.SRC.name}:{lineno}  {stmt}")
        assert not offenders, "成交价路径漏滑点（应含 SLIPPAGE）: " + " | ".join(offenders)
