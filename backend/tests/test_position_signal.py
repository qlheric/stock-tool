"""calc_position_signals 纯函数测试（不连库）。"""
from app.services.position_signal_service import calc_position_signals


def test_five_rules_each_hit_once():
    """构造 5 只不同情况的持仓，5 条规则各命中一次且互不误触。"""
    rows = [
        # trend_break：收盘跌破 20 日均线
        {"symbol": "000001", "name": "平安银行", "buy_price": 9.0, "stop_price": 8.0,
         "close": 9.8, "ma20": 10.0, "high_since_buy": 10.0},
        # trailing_stop：自持仓最高回撤 ≥10%
        {"symbol": "000002", "name": "万科A", "buy_price": 8.0, "stop_price": 8.0,
         "close": 8.9, "ma20": 8.0, "high_since_buy": 10.0},
        # stop_hit：收盘跌破止损价
        {"symbol": "000003", "name": "招商银行", "buy_price": 8.0, "stop_price": 9.0,
         "close": 8.5, "ma20": 8.0, "high_since_buy": 9.0},
        # emotion_ebb：情绪退潮且浮亏
        {"symbol": "000004", "name": "贵州茅台", "buy_price": 10.0, "stop_price": 8.0,
         "close": 9.5, "ma20": 9.0, "high_since_buy": 10.0},
        # near_target：距目标价不足 3%
        {"symbol": "000005", "name": "五粮液", "buy_price": 9.8, "stop_price": 9.0,
         "close": 10.0, "ma20": 9.8, "high_since_buy": 10.1, "target": 10.2},
    ]
    signals = calc_position_signals(rows, emotion_phase="退潮")
    types = {s["signal_type"] for s in signals}
    assert types == {"trend_break", "trailing_stop", "stop_hit", "emotion_ebb", "near_target"}


def test_multiple_signals_one_position_dedup():
    """一只持仓命中多条规则 → 返回多条信号且按类型去重。"""
    rows = [
        {"symbol": "000010", "name": "测试股", "buy_price": 9.0, "stop_price": 9.0,
         "close": 8.0, "ma20": 10.0, "high_since_buy": 10.0},
    ]
    signals = calc_position_signals(rows, emotion_phase="退潮")
    types = [s["signal_type"] for s in signals]
    assert set(types) == {"trend_break", "trailing_stop", "stop_hit", "emotion_ebb"}
    assert len(types) == len(set(types))  # 无重复信号类型


def test_empty_rows():
    """空 rows 返回空列表。"""
    assert calc_position_signals([], emotion_phase="退潮") == []


def test_missing_fields_skip_rules():
    """缺 ma20 / high_since_buy 的持仓不触发对应规则。"""
    rows = [
        # 缺 ma20：不触发 trend_break
        {"symbol": "000006", "name": "缺均线股", "buy_price": 9.0, "stop_price": 8.0,
         "close": 9.8, "high_since_buy": 10.0},
        # 缺 high_since_buy：不触发 trailing_stop
        {"symbol": "000007", "name": "缺高点股", "buy_price": 9.0, "stop_price": 8.0,
         "close": 9.5, "ma20": 9.0},
    ]
    signals = calc_position_signals(rows, emotion_phase="")
    assert signals == []
