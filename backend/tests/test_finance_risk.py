"""P2 财务排雷服务单元测试（纯函数，不连库）。

覆盖 detect_finance_risk 的全部 7 类信号判断、None 容忍、封顶与边界。
scan_finance_risk 依赖数据库（建 financial_metric 表较重），按 brief 跳过 DB 测试，只测纯函数。
"""
from app.services import finance_risk_service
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


class TestScanFinanceRiskTruncation:
    """scan_finance_risk 截断口径：必须给出「切片前命中总数」risky_total。

    立据：2026-10-02 DSH 派单 20261002-2210「排雷面板缺『截断前总数』字段」——
    前端 TrapPage.tsx:56 读 `risky.length`（切片后）⇒ 用户误以为"全市场只有 N 只暴雷"。
    本类用 monkeypatch 打桩 DB 与评分函数（不连库），造"命中 > limit"与"命中 < limit"两景。
    """

    class _Row:
        def __init__(self, ts_code):
            self.ts_code = ts_code
            self.report_date = "2024-03-31"
            self.eps = 1.0
            self.bps = 10.0
            self.roe = 10.0
            self.revenue_yoy = 0.0
            self.profit_yoy = 0.0
            self.gross_margin = 20.0
            self.debt_ratio = 50.0

    class _DB:
        """最小 db 桩：只满足 query().order_by().all() 链与上下文管理器。"""

        def __init__(self, rows):
            self._rows = rows

        def query(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def all(self):
            return self._rows

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _stub(self, monkeypatch, n_hits, score=99.0):
        rows = [self._Row(f"{i:06d}.SZ") for i in range(n_hits)]
        monkeypatch.setattr(finance_risk_service, "SessionLocal", lambda: self._DB(rows))
        monkeypatch.setattr(
            finance_risk_service,
            "detect_finance_risk",
            lambda seq: {"risk_score": score, "risk_level": "高风险",
                         "signals": [], "latest_report": "2024-03-31"},
        )

    def test_hits_over_limit_reports_true_total(self, monkeypatch):
        """命中 35 > limit 30：risky 被截到 30，但 risky_total 必须是 35（切片前）。"""
        self._stub(monkeypatch, 35)
        out = finance_risk_service.scan_finance_risk(limit=30)
        assert len(out["risky"]) == 30, "risky 应按 limit 截断"
        assert out["risky_total"] == 35, "risky_total 必须是切片前总数"
        assert out["risky_total"] > len(out["risky"])
        assert out["limit"] == 30

    def test_hits_under_limit_total_equals_len(self, monkeypatch):
        """命中 5 < limit：未截断，risky_total 与 len(risky) 相等。"""
        self._stub(monkeypatch, 5)
        out = finance_risk_service.scan_finance_risk(limit=30)
        assert out["risky_total"] == 5 == len(out["risky"])
