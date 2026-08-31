"""Tushare 每日交叉校验纯函数测试（D9-P1，2026-08-31）。

只测对比纯逻辑（_diff_stock_lists / _diff_valuation），不发起网络调用——
免费档 1 次/小时限频，网络验证用每日调度或 scripts/tushare_probe.py 手工执行。
"""
from app.services.tushare_check_service import _diff_stock_lists, _diff_valuation


def test_diff_stock_lists_finds_missing():
    local = {"600519.SH", "000001.SZ"}
    remote = [
        {"ts_code": "600519.SH", "name": "贵州茅台"},
        {"ts_code": "000001.SZ", "name": "平安银行"},
        {"ts_code": "688836.SH", "name": "宇树科技"},
    ]
    missing = _diff_stock_lists(local, remote)
    assert [m["ts_code"] for m in missing] == ["688836.SH"]


def test_diff_stock_lists_no_missing():
    local = {"600519.SH"}
    remote = [{"ts_code": "600519.SH"}]
    assert _diff_stock_lists(local, remote) == []


def test_diff_valuation_consistent():
    local = {("600519.SH", "pe_ttm"): 30.0, ("600519.SH", "pb"): 8.0}
    remote = [{"ts_code": "600519.SH", "pe_ttm": 30.0, "pb": 8.0}]
    assert _diff_valuation(local, remote) == []


def test_diff_valuation_alerts_over_threshold():
    local = {("600519.SH", "pe_ttm"): 40.0}  # vs Tushare 30 → 偏差 33%
    remote = [{"ts_code": "600519.SH", "pe_ttm": 30.0, "pb": None}]
    alerts = _diff_valuation(local, remote)
    assert len(alerts) == 1
    a = alerts[0]
    assert a["ts_code"] == "600519.SH"
    assert a["indicator"] == "pe_ttm"
    assert a["local"] == 40.0
    assert a["tushare"] == 30.0
    assert abs(a["dev"] - 1 / 3) < 0.001


def test_diff_valuation_skips_nonpositive_and_missing():
    local = {("000001.SZ", "pb"): 1.0}
    remote = [
        {"ts_code": "000001.SZ", "pe_ttm": -5.0, "pb": 1.0},   # 负 PE 跳过
        {"ts_code": "000002.SZ", "pe_ttm": 0.0, "pb": 100.0},  # 0 值跳过
        {"ts_code": "000003.SZ", "pe_ttm": 20.0},              # 本地缺失跳过
    ]
    assert _diff_valuation(local, remote) == []


def test_diff_valuation_custom_threshold():
    local = {("600519.SH", "pb"): 9.0}
    remote = [{"ts_code": "600519.SH", "pb": 8.0}]  # 偏差 12.5%
    assert _diff_valuation(local, remote, threshold=0.20) == []
    assert len(_diff_valuation(local, remote, threshold=0.10)) == 1
