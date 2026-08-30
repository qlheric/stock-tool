"""P2 财务排雷服务单元测试（纯函数，不连库）。

覆盖 detect_finance_risk 的全部 7 类信号判断、None 容忍、封顶与边界。
scan_finance_risk 依赖数据库（建 financial_metric 表较重），按 brief 跳过 DB 测试，只测纯函数。
"""
from app.services.finance_risk_service import detect_finance_risk


class TestDetectFinanceRisk:
    def test_healthy_no_signal(self):
        """全健康数据：营收+10%、毛利稳、ROE 15、负债 40 → score 0、低风险、signals 空。"""
        metrics = [
            {"report_date": "2024-03-31", "revenue_yoy": 10.0, "gross_margin": 30.0,
             "profit_yoy": 10.0, "roe": 15.0, "debt_ratio": 40.0},
            {"report_date": "2024-06-30", "revenue_yoy": 10.0, "gross_margin": 30.0,
             "profit_yoy": 10.0, "roe": 15.0, "debt_ratio": 40.0},
        ]
        r = detect_finance_risk(metrics)
        assert r["risk_score"] == 0
        assert r["risk_level"] == "低风险"
        assert r["signals"] == []
        assert r["latest_report"] == "2024-06-30"

    def test_revenue_decline_and_high_debt(self):
        """营收连续下滑且为负 + 高负债 → score 40、中风险，signals 含两条。"""
        metrics = [
            {"report_date": "2024-03-31", "revenue_yoy": -3.2, "gross_margin": 30.0,
             "profit_yoy": 10.0, "roe": 15.0, "debt_ratio": 40.0},
            {"report_date": "2024-06-30", "revenue_yoy": -8.1, "gross_margin": 30.0,
             "profit_yoy": 10.0, "roe": 15.0, "debt_ratio": 72.5},
        ]
        r = detect_finance_risk(metrics)
        assert r["risk_score"] == 40
        assert r["risk_level"] == "中风险"
        ids = {s["id"] for s in r["signals"]}
        assert ids == {"revenue_decline", "high_debt"}
        rev = next(s for s in r["signals"] if s["id"] == "revenue_decline")
        assert "2024Q1" in rev["evidence"] and "-3.2" in rev["evidence"] and "-8.1" in rev["evidence"]

    def test_five_signals_cap_100(self):
        """5 条核心信号全命中，另构造现金流、应收字段也命中 → 7 条 140 分封顶 100、高风险。"""
        metrics = [
            {"report_date": "2024-03-31", "revenue_yoy": -1.0, "gross_margin": 40.0,
             "profit_yoy": -1.0, "roe": 6.0, "debt_ratio": 60.0,
             "ocf": 10.0, "receivable_yoy": 5.0},
            {"report_date": "2024-06-30", "revenue_yoy": -5.0, "gross_margin": 38.0,
             "profit_yoy": -5.0, "roe": 3.0, "debt_ratio": 75.0,
             "ocf": -20.0, "receivable_yoy": 60.0},
        ]
        r = detect_finance_risk(metrics)
        assert r["risk_score"] == 100  # 140 分封顶
        assert r["risk_level"] == "高风险"
        ids = {s["id"] for s in r["signals"]}
        for sid in ("revenue_decline", "gross_margin_decline", "profit_decline",
                    "roe_decline", "high_debt"):
            assert sid in ids
        # 构造的现金流 / 应收字段同样命中，验证封顶逻辑
        assert "cashflow_turn_negative" in ids
        assert "receivable_inventory_abnormal" in ids

    def test_all_fields_missing(self):
        """字段全部缺失（全 None / 空 dict）→ 不崩，checked 为空，signals 空、score 0。"""
        r = detect_finance_risk([{"eps": None, "roe": None, "debt_ratio": None, "revenue_yoy": None}])
        assert r["risk_score"] == 0
        assert r["signals"] == []
        assert r["checked"] == []  # 字段缺失 / 全 None 的信号不在 checked
        assert r["latest_report"] == ""

        r2 = detect_finance_risk([{}])
        assert r2["risk_score"] == 0
        assert r2["signals"] == []

    def test_single_period(self):
        """只有一期数据：连续类信号不命中，最新期单点信号（高负债）仍可命中。"""
        metrics = [
            {"report_date": "2024-03-31", "revenue_yoy": -10.0, "gross_margin": 20.0,
             "profit_yoy": -10.0, "roe": 3.0, "debt_ratio": 80.0},
        ]
        r = detect_finance_risk(metrics)
        ids = {s["id"] for s in r["signals"]}
        assert ids == {"high_debt"}
        assert r["risk_score"] == 20
        assert r["risk_level"] == "中风险"
        # 字段存在，连续类信号仍被"检查"，只是数据不足不命中
        assert "营收恶化" in r["checked"]
        assert "高负债" in r["checked"]

    def test_empty_input(self):
        """输入空列表 → 安全返回。"""
        r = detect_finance_risk([])
        assert r["risk_score"] == 0
        assert r["risk_level"] == "低风险"
        assert r["signals"] == []
        assert r["checked"] == []
        assert r["latest_report"] == ""
