"""assemble_card 纯函数测试（不连库，get_stock_card 联调由 DSH 做）。"""
from app.services.stock_card_service import assemble_card


def test_assemble_card_all_none_or_empty():
    """全 None / 空 → 各键 None（unlock 空数组），不崩溃。"""
    result = assemble_card(None, None, None, None, None, None, [], None, None, None)

    assert result["basic"] is None
    assert result["board"] is None
    assert result["quote"] is None
    assert result["finance"] is None
    assert result["risk"] is None
    assert result["valuation"] is None
    assert result["unlock"] == []
    assert result["pledge"] is None
    assert result["lhb"] is None
    assert result["ths_reason"] is None


def test_assemble_card_normal():
    """正常输入 → 各键正确映射，unlock 逐条附 risk 分级。"""
    basic = {
        "ts_code": "600519.SH",
        "symbol": "600519",
        "name": "贵州茅台",
        "industry": "白酒",
        "market": "SH",
        "list_date": "2001-08-27",
        "total_share": 125619.78,
        "float_share": 125619.78,
    }
    quote = {"trade_date": "2026-08-15", "close": 1500.0, "pct_chg": 2.5}
    finance = {
        "report_date": "2026-06-30",
        "roe": 20.0,
        "revenue_yoy": 10.0,
        "profit_yoy": 12.0,
        "gross_margin": 90.0,
        "debt_ratio": 30.0,
    }
    risk = {"risk_score": 20, "risk_level": "中风险", "signals": [], "checked": [], "latest_report": "2026-06-30"}
    valuation = {"pe_ttm": 25.0, "pb": 8.0}
    unlock = [
        {"free_date": "2026-08-20", "ratio": 6.0},
        {"free_date": "2026-08-25", "ratio": 4.0},
        {"free_date": "2026-09-01", "ratio": 1.0},
    ]
    pledge = {"trade_date": "2026-08-15", "pledge_ratio": 5.0, "pledge_mv": 100000.0}
    lhb = {"times": 3, "net": 12345.6}
    ths = {"reason": "白酒涨价"}

    result = assemble_card(basic, "白酒", quote, finance, risk, valuation, unlock, pledge, lhb, ths)

    # 各键正确映射
    assert result["basic"] == basic
    assert result["board"] == "白酒"
    assert result["quote"] == quote
    assert result["finance"] == finance
    assert result["risk"] == risk
    assert result["valuation"] == valuation
    assert result["pledge"] == pledge
    assert result["lhb"] == {"times": 3, "net": 12345.6}
    assert result["ths_reason"] == "白酒涨价"

    # unlock：逐条附 risk（6.0 高冲击 / 4.0 中冲击 / 1.0 低冲击）
    assert len(result["unlock"]) == 3
    assert result["unlock"][0] == {"free_date": "2026-08-20", "ratio": 6.0, "risk": "高冲击"}
    assert result["unlock"][1] == {"free_date": "2026-08-25", "ratio": 4.0, "risk": "中冲击"}
    assert result["unlock"][2] == {"free_date": "2026-09-01", "ratio": 1.0, "risk": "低冲击"}


def test_assemble_card_empty_unlock():
    """unlock 空列表 → unlock 空数组。"""
    result = assemble_card(None, None, None, None, None, None, [], None, None, None)
    assert result["unlock"] == []
