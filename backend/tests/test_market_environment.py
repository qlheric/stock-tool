"""市场环境状态机纯函数测试（不连库，仅测 judge_environment）。"""
from app.services.market_environment_service import judge_environment


def _up_closes(n: int = 60, base: float = 3000.0, step: float = 2.0) -> list[float]:
    """构造递增收盘价序列（按时间升序）。"""
    return [base + step * i for i in range(n)]


def test_上升趋势_判定为牛():
    closes = _up_closes()
    result = judge_environment(closes)
    assert result["env"] == "牛"
    assert result["position_multiplier"] == 1.2


def test_下降趋势_判定为熊():
    closes = [3000.0 - 2.0 * i for i in range(60)]
    result = judge_environment(closes)
    assert result["env"] == "熊"
    assert result["position_multiplier"] == 0.5


def test_盘整_判定为震荡():
    # 收盘价在 3000 附近小幅波动，整体持平，斜率接近 0
    closes = [3000.0 + (i % 3 - 1) for i in range(60)]
    result = judge_environment(closes)
    assert result["env"] == "震荡"
    assert result["position_multiplier"] == 1.0


def test_数据不足_判定为unknown():
    result = judge_environment([3000.0 + i for i in range(5)])
    assert result["env"] == "unknown"
    assert result["position_multiplier"] == 0.8


def test_量能趋势_近5日量高():
    closes = _up_closes()
    # 前 55 日量能 1000，近 5 日量能 2000（放量）
    amounts = [1000.0] * 55 + [2000.0] * 5
    result = judge_environment(closes, amounts)
    # 近5日均量 2000 / 近20日均量 (15*1000+5*2000)/20=1250 = 1.6
    assert result["volume_trend"] is not None
    assert abs(result["volume_trend"] - 1.6) < 0.01
