"""操作预判服务单元测试（复盘核心：信号 → 操作）。

覆盖：
- 大盘指引：牛/熊/震荡仓位建议 + 类型股票操作偏好
- 持仓预判：卖出信号(止损/趋势破坏/临近止盈) / 趋势持有 / 超买做T / 加仓
- 交易周期判定：长线/波段中线/短线/短线波段（趋势多周期 + 基本面）
- 建仓候选：建仓质量分（信号+共振+盈亏比+历史回测+维度共振）分级
  / 轻仓试探 / 等待回调 / 观察 / 不建议 / 数据不足 / 回测差降级
"""
from app.services.forecast_service import (
    LVL_BUILD,
    LVL_DANGER,
    LVL_GOOD,
    LVL_INFO,
    LVL_WARN,
    OP_ADD,
    OP_AVOID,
    OP_BUILD,
    OP_HOLD,
    OP_TAKE_PROFIT,
    OP_T,
    OP_TRIAL,
    OP_WAIT,
    OP_WATCH,
    _compute_build_score,
    calc_candidate_forecast,
    calc_position_forecast,
    judge_horizon,
    judge_market_guide,
)


def make_card(direction="hold", score=0, confidence="中", level=3, trend_label="金叉共振",
              entry=(10.0, 10.5), stop=9.5, ratio=2.0, tech=5.0, fund=5.0):
    dims = [
        {"dim": "technical", "score": tech},
        {"dim": "fund", "score": fund},
        {"dim": "news", "score": 0},
        {"dim": "futures", "score": 0},
        {"dim": "market", "score": 0},
        {"dim": "fundamental", "score": 0},
    ]
    return {
        "signal": {"score": score, "direction": direction, "confidence": confidence, "dims": dims},
        "trend": {"resonance": {"level": level, "label": trend_label}},
        "levels": {"entry": list(entry), "stop": stop, "targets": [11.5, 12.0], "ratio": ratio},
    }


def make_bt(win_rate=55.0, trade_count=6, profit_factor=1.5, max_drawdown=12.0):
    return {
        "win_rate": win_rate, "trade_count": trade_count, "profit_factor": profit_factor,
        "max_drawdown": max_drawdown, "annualized": 8.0, "period": "2025-08~2026-08",
    }


def make_row(symbol="600519", name="测试股", close=10.5, buy_price=10.0, stop_price=9.5,
             ma20=10.2, high_since_buy=10.8, card=None, rsi14=None):
    return {
        "symbol": symbol, "name": name, "close": close, "buy_price": buy_price,
        "stop_price": stop_price, "ma20": ma20, "high_since_buy": high_since_buy,
        "card": card, "rsi14": rsi14,
    }


class TestMarketGuide:
    def test_bull_heavy_position(self):
        g = judge_market_guide("牛", 1.2)
        assert "重仓" in g["position_advice"]
        assert g["position_multiplier"] == 1.2
        assert len(g["stock_type_advice"]) >= 4

    def test_bear_defensive(self):
        g = judge_market_guide("熊", 0.5)
        assert "轻仓" in g["position_advice"] or "空仓" in g["position_advice"]
        assert g["position_multiplier"] == 0.5

    def test_oscillation_half(self):
        g = judge_market_guide("震荡", 1.0)
        assert "半仓" in g["position_advice"]

    def test_emotion_high_note(self):
        g = judge_market_guide("牛", 1.2, emotion_score=80)
        assert "情绪高涨" in g["emotion_note"]
        assert g["emotion_note"] in g["summary"]

    def test_unknown_safe(self):
        g = judge_market_guide("unknown", 0.8)
        assert "数据不足" in g["position_advice"]


class TestPositionForecast:
    def test_trend_break_stop_out(self):
        # 收盘 < MA20 → 趋势破坏（danger）→ 止损离场
        rows = [make_row(close=10.0, ma20=10.2)]
        out = calc_position_forecast(rows)
        assert out[0]["operation"] == OP_AVOID or out[0]["operation"] != OP_HOLD
        assert out[0]["operation_level"] == LVL_DANGER
        assert "止损" in out[0]["advice"]

    def test_near_target_take_profit(self):
        # 收盘接近 target 需在 row 提供 target —— calc_position_signals 需要 target 字段
        row = make_row(close=10.4, ma20=9.8)
        row["target"] = 10.5  # 距目标 0.96% ≤3%
        out = calc_position_forecast([row])
        assert out[0]["operation"] == OP_TAKE_PROFIT
        assert out[0]["operation_level"] == LVL_INFO

    def test_strong_buy_hold_or_add(self):
        card = make_card(direction="buy", score=40, confidence="强", level=5, trend_label="主升共振")
        row = make_row(close=10.2, ma20=9.8, card=card)
        out = calc_position_forecast([row])
        assert out[0]["operation"] in (OP_HOLD, OP_ADD)
        assert out[0]["operation_level"] == LVL_GOOD

    def test_overbought_do_t(self):
        # 强买入 + 短线超买（RSI>70）→ 做T
        card = make_card(direction="buy", score=40, confidence="强", level=5)
        row = make_row(close=10.2, ma20=9.8, card=card, rsi14=78.0)
        out = calc_position_forecast([row])
        assert out[0]["operation"] == OP_T

    def test_sell_signal_reduce(self):
        card = make_card(direction="sell", score=-40, confidence="弱", level=1)
        row = make_row(close=10.5, ma20=10.2, high_since_buy=10.8, card=card)
        out = calc_position_forecast([row])
        assert out[0]["operation_level"] == LVL_WARN
        assert "减仓" in out[0]["advice"] or "减仓" in out[0]["operation"]

    def test_empty_rows(self):
        assert calc_position_forecast([]) == []

    def test_sort_danger_first(self):
        safe = make_row(symbol="600000", close=10.5, ma20=10.2, high_since_buy=10.8,
                        card=make_card(direction="buy", score=30, confidence="强", level=5))
        danger = make_row(symbol="600001", close=10.0, ma20=10.2, high_since_buy=10.8)
        out = calc_position_forecast([safe, danger])
        assert out[0]["symbol"] == "600001"  # danger 排最前


class TestHorizon:
    """交易周期判定（短/中/长线）。"""

    def _card(self, daily="上升", weekly="上升", monthly="上升", fund=5.0):
        return {
            "trend": {
                "daily": {"state": daily},
                "weekly": {"state": weekly},
                "monthly": {"state": monthly},
            },
            "signal": {"dims": [
                {"dim": "fundamental", "score": fund},
                {"dim": "technical", "score": 5},
            ]},
        }

    def test_long_when_weekly_monthly_up_and_fund(self):
        r = judge_horizon(self._card(monthly="上升", fund=8.0))
        assert r["key"] == "long"
        assert r["label"] == "长线"

    def test_mid_when_weekly_up(self):
        r = judge_horizon(self._card(monthly="震荡", fund=0))
        assert r["key"] == "mid"
        assert r["label"] == "波段/中线"

    def test_short_mid_when_daily_up_weekly_flat(self):
        r = judge_horizon(self._card(weekly="震荡", monthly="下降", fund=-5))
        assert r["key"] == "short_mid"

    def test_short_when_weak(self):
        r = judge_horizon(self._card(daily="下降", weekly="下降", monthly="下降", fund=-8))
        assert r["key"] == "short"

    def test_none_card_default_mid(self):
        r = judge_horizon(None)
        assert r["key"] == "mid"

    def test_advice_present(self):
        for key in ["short", "short_mid", "mid", "mid_long", "long"]:
            assert judge_horizon(self._card())["advice"]


class TestBuildScore:
    """建仓质量分公式。"""

    def test_strong_signals_score_high(self):
        s = _compute_build_score("buy", 30, "强", 4, 2.0, make_bt(win_rate=55, trade_count=6), 5.0, 5.0)
        assert s >= 60

    def test_poor_backtest_lowers(self):
        good = _compute_build_score("buy", 30, "强", 4, 2.0, make_bt(win_rate=60, trade_count=8), 5.0, 5.0)
        poor = _compute_build_score("buy", 30, "强", 4, 2.0, make_bt(win_rate=25, trade_count=8), 5.0, 5.0)
        assert poor < good - 5

    def test_no_backtest_reduced(self):
        with_bt = _compute_build_score("buy", 30, "强", 4, 2.0, make_bt(win_rate=60, trade_count=8), 5.0, 5.0)
        without = _compute_build_score("buy", 30, "强", 4, 2.0, None, 5.0, 5.0)
        assert with_bt > without

    def test_ratio_protection(self):
        high = _compute_build_score("buy", 30, "中", 3, 2.5, None, 5.0, 5.0)
        low = _compute_build_score("buy", 30, "中", 3, 0.8, None, 5.0, 5.0)
        assert high > low


class TestCandidateForecast:
    def test_build_when_buy_resonance_and_bt(self):
        card = make_card(direction="buy", score=30, confidence="强", level=4)
        r = calc_candidate_forecast("早盘宝", "300233", "测试药", 60.1, "重点布局", card, 1.0, make_bt())
        assert r["operation"] == OP_BUILD
        assert r["build_position"] is True
        assert r["operation_level"] == LVL_BUILD
        assert r["build_score"] is not None and r["build_score"] >= 62
        assert any("历史回测" in l for l in r["logic"])
        assert any("盈亏比" in l for l in r["logic"])
        assert r["stop"] == 9.5

    def test_backtest_poor_downgrades_build(self):
        # 信号/共振强但历史回测差（win<40）→ 不允许建仓，降为试探
        card = make_card(direction="buy", score=30, confidence="强", level=4)
        r = calc_candidate_forecast("早盘宝", "300233", "测试药", 60.1, "重点布局", card, 1.0, make_bt(win_rate=32, trade_count=8))
        assert r["operation"] != OP_BUILD
        assert r["build_position"] is False
        assert any("回测胜率偏低" in l for l in r["logic"])

    def test_backtest_insufficient_samples(self):
        # 回测样本<3 不采信：build 需回落 fallback（buy+4星+置信强 允许）
        card = make_card(direction="buy", score=35, confidence="强", level=5)
        r = calc_candidate_forecast("盘尾宝", "601728", "测试电信", 84.4, "", card, 1.0, make_bt(win_rate=80, trade_count=2))
        assert r["operation"] in (OP_BUILD, OP_TRIAL)

    def test_strong_trend_alone_build_with_bt(self):
        # 观望但 主升共振5星 + 高分 + 置信强 + 高回测 → 建议建仓
        card = make_card(direction="hold", score=40, confidence="强", level=5)
        r = calc_candidate_forecast("盘尾宝", "601728", "测试电信", 84.4, "", card, 1.0, make_bt(win_rate=70, trade_count=8))
        assert r["operation"] == OP_BUILD

    def test_trial_when_hold_decent(self):
        card = make_card(direction="hold", score=5, confidence="中", level=3)
        r = calc_candidate_forecast("早盘宝", "300471", "测试股", 58.4, "关注", card, 1.0)
        assert r["operation"] == OP_TRIAL
        assert r["build_position"] is False

    def test_avoid_when_sell(self):
        card = make_card(direction="sell", score=-30, confidence="弱", level=1)
        r = calc_candidate_forecast("早盘宝", "600000", "测试", 50.0, "", card, 1.0)
        assert r["operation"] == OP_AVOID
        assert r["operation_level"] == LVL_DANGER

    def test_wait_in_bear_market(self):
        # 熊市（乘数 0.5）：买入但无强共振 → 等待回调
        card = make_card(direction="buy", score=15, confidence="中", level=3)
        r = calc_candidate_forecast("早盘宝", "300001", "测试", 60.0, "关注", card, 0.5)
        assert r["operation"] == OP_WAIT

    def test_watch_when_no_card(self):
        r = calc_candidate_forecast("盘尾宝", "000001", "测试", None, "", None, 1.0)
        assert r["operation"] == OP_WATCH
        assert r["build_position"] is False
        assert r["build_score"] is None

    def test_watch_when_flat(self):
        card = make_card(direction="hold", score=-5, confidence="弱", level=2)
        r = calc_candidate_forecast("盘尾宝", "000002", "测试", 50.0, "", card, 1.0)
        assert r["operation"] == OP_WATCH

    def test_sorted_build_first(self):
        build = calc_candidate_forecast("早盘宝", "300001", "A", 60.0, "", make_card(direction="buy", score=30, confidence="强", level=4), 1.0, make_bt())
        watch = calc_candidate_forecast("早盘宝", "300002", "B", 50.0, "", make_card(direction="hold", score=-5, confidence="弱", level=2), 1.0)
        assert build["operation"] == OP_BUILD
        assert watch["operation"] == OP_WATCH
        assert (build["build_score"] or 0) > (watch["build_score"] or 0)
