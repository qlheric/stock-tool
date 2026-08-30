"""money_effect_trend 纯函数测试（不连库）。"""
from app.services.money_effect_service import money_effect_trend


def _rows(*avgs):
    """用 avg_pct 序列构造 trade_date 升序的 rows。"""
    return [
        {"trade_date": f"2024-01-{i + 1:02d}", "prev_limit_up_avg_pct": v}
        for i, v in enumerate(avgs)
    ]


def test_money_effect_improving():
    """最近3日 [2,3,2.5] > 前3日 [0.5,0.2,-0.1] → 升温。"""
    result = money_effect_trend(_rows(0.5, 0.2, -0.1, 2, 3, 2.5))
    assert result["improving"] is True
    assert result["label"] == "赚钱效应升温"


def test_money_effect_cooling():
    """最近3日 [0.5,0,-1] < 前3日 [2,1.5,2] → 降温。"""
    result = money_effect_trend(_rows(2, 1.5, 2, 0.5, 0, -1))
    assert result["improving"] is False
    assert result["label"] == "赚钱效应降温"


def test_money_effect_flat():
    """两侧相近 → 持平。"""
    result = money_effect_trend(_rows(1, 1, 1, 1, 1, 1))
    assert result["label"] == "赚钱效应持平"


def test_money_effect_empty():
    """空序列 → 数据不足、trend 为 None。"""
    result = money_effect_trend([])
    assert result["label"] == "数据不足"
    assert result["trend_3d"] is None
    assert result["trend_5d"] is None
    assert result["improving"] is None


def test_money_effect_single_day():
    """单日 → 数据不足、trend 为 None。"""
    result = money_effect_trend(_rows(2.0))
    assert result["label"] == "数据不足"
    assert result["trend_3d"] is None
    assert result["trend_5d"] is None
