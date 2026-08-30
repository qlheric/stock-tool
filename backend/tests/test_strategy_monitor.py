"""monitor_by_environment 纯函数测试（不连库，直接构造 rows + env_map）。"""
from collections import namedtuple

from app.services.strategy_monitor_service import monitor_by_environment

# 模拟选股记录：monitor 只依赖 pick_date / pct_1d 两个字段
Row = namedtuple("Row", ["pick_date", "pct_1d"])


def _rows(dates, pcts):
    """按日期/涨跌构造记录列表（pct_1d>0 记为盈利）。"""
    return [Row(pick_date=d, pct_1d=p) for d, p in zip(dates, pcts)]


def _dates(prefix, n, start=1):
    """生成 n 个连续日期字符串，如 _dates("2024-01-", 12) -> 01..12。"""
    return [f"{prefix}{start + i:02d}" for i in range(n)]


def test_three_envs_normal_fail_insufficient():
    """三环境各有数据：牛 normal / 震荡 fail / 熊 insufficient。"""
    rows = []
    # 牛：12 笔全胜 -> 胜率 100% -> normal
    bull_dates = _dates("2024-01-", 12)
    rows += _rows(bull_dates, [1.0] * 12)
    # 震荡：10 笔 3 胜 7 负 -> 胜率 30%（<40%）-> fail
    chop_dates = _dates("2024-02-", 10)
    rows += _rows(chop_dates, [1.0] * 3 + [-1.0] * 7)
    # 熊：8 笔（<10）-> insufficient
    bear_dates = _dates("2024-03-", 8)
    rows += _rows(bear_dates, [1.0] * 4 + [-1.0] * 4)

    env_map = {}
    env_map.update({d: "牛" for d in bull_dates})
    env_map.update({d: "震荡" for d in chop_dates})
    env_map.update({d: "熊" for d in bear_dates})

    result = monitor_by_environment(rows, env_map)

    assert result["total"] == 30
    assert set(result["by_env"].keys()) == {"牛", "震荡", "熊"}
    assert result["by_env"]["牛"]["status"] == "normal"
    assert result["by_env"]["震荡"]["status"] == "fail"
    assert result["by_env"]["熊"]["status"] == "insufficient"
    assert result["failed_envs"] == ["震荡"]
    assert result["decayed_envs"] == []


def test_single_env_only():
    """只有震荡一种环境 -> by_env 单键。"""
    dates = _dates("2024-04-", 10)
    rows = _rows(dates, [1.0] * 3 + [-1.0] * 7)
    env_map = {d: "震荡" for d in dates}

    result = monitor_by_environment(rows, env_map)

    assert result["total"] == 10
    assert list(result["by_env"].keys()) == ["震荡"]
    assert result["failed_envs"] == ["震荡"]


def test_empty_rows():
    """空 rows -> total 0、by_env 空。"""
    result = monitor_by_environment([], {})

    assert result["total"] == 0
    assert result["by_env"] == {}
    assert result["failed_envs"] == []
    assert result["decayed_envs"] == []


def test_missing_env_falls_to_unknown():
    """env_map 缺失日期的行归入 unknown。"""
    rows = _rows(
        ["2024-05-01", "2024-05-02", "2024-05-03"],
        [1.0, -1.0, 1.0],
    )
    env_map = {"2024-05-01": "牛"}  # 仅第一天有环境，其余缺失

    result = monitor_by_environment(rows, env_map)

    assert set(result["by_env"].keys()) == {"牛", "unknown"}
    assert result["by_env"]["牛"]["recent_samples"] == 1
    assert result["by_env"]["unknown"]["recent_samples"] == 2
    assert result["total"] == 3
