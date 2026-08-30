"""P2 限售解禁纯函数测试（不连库，仅 unlock_risk 与 unlock_warnings）。"""
import datetime as dt

from app.services.unlock_service import unlock_risk, unlock_warnings


def _d(offset: int) -> str:
    """今天 + offset 天的日期字符串（动态生成，避免硬编码今天）。"""
    return (dt.date.today() + dt.timedelta(days=offset)).strftime("%Y-%m-%d")


def test_unlock_risk_five_levels():
    """五档分级：未知 / 高 / 中 / 低 / 无影响。"""
    assert unlock_risk(None) == "未知"
    assert unlock_risk(6.0) == "高冲击"
    assert unlock_risk(4.0) == "中冲击"
    assert unlock_risk(1.5) == "低冲击"
    assert unlock_risk(0) == "无影响"


def test_unlock_warnings_filters_future_days():
    """只统计未来 days 天内的行：未来 10 天保留，未来 40 天/过去剔除。"""
    rows = [
        {"symbol": "000001", "name": "甲", "free_date": _d(10), "ratio": 6.0},
        {"symbol": "000002", "name": "乙", "free_date": _d(40), "ratio": 8.0},
        {"symbol": "000003", "name": "丙", "free_date": _d(-5), "ratio": 9.0},
    ]
    r = unlock_warnings(rows, days=30)
    assert r["total"] == 1
    assert r["high_count"] == 1
    assert r["mid_count"] == 0
    assert len(r["top"]) == 1
    assert r["top"][0]["symbol"] == "000001"
    assert r["top"][0]["risk"] == "高冲击"


def test_unlock_warnings_count_and_sort():
    """high/mid 计数正确，top 按 ratio 降序且每条带 risk 字段。"""
    rows = [
        {"symbol": "A", "name": "a", "free_date": _d(5), "ratio": 1.5},
        {"symbol": "B", "name": "b", "free_date": _d(10), "ratio": 4.0},
        {"symbol": "C", "name": "c", "free_date": _d(15), "ratio": 6.0},
        {"symbol": "D", "name": "d", "free_date": _d(20), "ratio": 3.0},
    ]
    r = unlock_warnings(rows, days=30)
    assert r["total"] == 4
    assert r["high_count"] == 1  # 6.0
    assert r["mid_count"] == 2  # 4.0 / 3.0
    assert [x["symbol"] for x in r["top"]] == ["C", "B", "D", "A"]
    assert all("risk" in x for x in r["top"])
    assert r["top"][0]["risk"] == "高冲击"


def test_unlock_warnings_empty_safe():
    """空输入安全：全 0，top 为空。"""
    r = unlock_warnings([], days=30)
    assert r["total"] == 0
    assert r["high_count"] == 0
    assert r["mid_count"] == 0
    assert r["top"] == []
