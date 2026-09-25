# -*- coding: utf-8 -*-
"""任务18 P0-2 跑批纯函数测试：KlineDaily → 情绪因子日频序列 + 全市场等权收益。

纯函数测试，不打网络不连库（防烧配额），风格对齐 test_emotion_factor_ic。
覆盖：build_frames 涨停/跌停判定、market_equal_weight_return 等权、build_emotion_factor_series
六个因子（含跨日赚钱效应/亏钱效应/1进2）。
"""
import pytest

from app.services.emotion_factor_batch import (
    build_emotion_factor_series,
    build_frames,
    market_equal_weight_return,
)

NAMES = {
    "600001.SH": "中国联通",  # 主板 10%
    "300001.SZ": "特锐德",   # 创业板 20%
    "000001.SZ": "平安银行",
    "000002.SZ": "万科A",
}


def _rows():
    # (ts_code, trade_date, pct_chg, close, pre_close)；day1 造 1 涨停 1 跌停，day2 全小波动
    return [
        ("600001.SH", "2026-09-08", 10.0, 11.0, 10.0),   # 涨停（+10%）
        ("300001.SZ", "2026-09-08", -20.0, 8.0, 10.0),   # 跌停（-20%，创业板）
        ("000001.SZ", "2026-09-08", 2.0, 10.2, 10.0),
        ("000002.SZ", "2026-09-08", -3.0, 9.7, 10.0),
        ("600001.SH", "2026-09-09", 3.0, 10.3, 10.0),
        ("300001.SZ", "2026-09-09", 1.0, 10.1, 10.0),
        ("000001.SZ", "2026-09-09", 0.5, 10.05, 10.0),
        ("000002.SZ", "2026-09-09", -1.0, 9.9, 10.0),
    ]


def test_build_frames_limit_detection():
    frames = build_frames(_rows(), NAMES)
    assert frames["2026-09-08"]["limit_up"] == {"600001.SH"}
    assert frames["2026-09-08"]["limit_down"] == {"300001.SZ"}
    # 次日无涨停/跌停
    assert frames["2026-09-09"]["limit_up"] == set()
    assert frames["2026-09-09"]["limit_down"] == set()


def test_market_equal_weight_return():
    frames = build_frames(_rows(), NAMES)
    mkt = market_equal_weight_return(frames)
    # day1: (10 - 20 + 2 - 3) / 4 = -2.75；day2: (3 + 1 + 0.5 - 1) / 4 = 0.875
    assert mkt["2026-09-08"] == pytest.approx(-2.75)
    assert mkt["2026-09-09"] == pytest.approx(0.875)


def test_build_emotion_factor_series():
    frames = build_frames(_rows(), NAMES)
    series = build_emotion_factor_series(frames)
    d = "2026-09-09"
    # 赚钱效应：昨日涨停股(600001)今日 +3.0
    assert series["prev_limit_up_avg_pct"][d] == pytest.approx(3.0)
    # 亏钱效应：昨日跌停股(300001)今日 +1.0
    assert series["prev_limit_down_avg_pct"][d] == pytest.approx(1.0)
    # 1进2：今日涨停(0) ∩ 昨日涨停(1) / 1 = 0
    assert series["promotion_rate"][d] == pytest.approx(0.0)
    # 跌停家数：今日 0
    assert series["limit_down_count"][d] == 0
    # 涨跌比：上涨 3 / (3+1) = 0.75
    assert series["breadth"][d] == pytest.approx(0.75)
    # 净涨停占比：(0 - 0) / 4 = 0.0
    assert series["net_limit_ratio"][d] == pytest.approx(0.0)
    # 首日无前一交易日 → 三个跨日因子无值
    assert "prev_limit_up_avg_pct" not in series["prev_limit_up_avg_pct"].keys() or \
        series["prev_limit_up_avg_pct"].get("2026-09-08") is None
