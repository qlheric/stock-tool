"""P2 股权质押排雷服务单元测试（纯函数，不连库）。

覆盖 pledge_risk 六档边界、pledge_warnings 聚合计数 / 降序 top / 空输入安全。
DB 函数依赖数据库，按 brief 跳过 DB 测试，只测纯函数。
"""
from app.services.pledge_service import pledge_risk, pledge_warnings


class TestPledgeRisk:
    def test_pledge_risk_levels(self):
        """六档边界：None/50/30/20/10/5 → 未知/极高/高/中/低/安全。"""
        assert pledge_risk(None) == "未知"
        assert pledge_risk(50) == "极高风险"
        assert pledge_risk(30) == "高风险"
        assert pledge_risk(20) == "中风险"
        assert pledge_risk(10) == "低风险"
        assert pledge_risk(5) == "安全"


class TestPledgeWarnings:
    def test_counts_and_top_desc(self):
        """5 行不同比例：high/mid 计数正确、top 降序带 risk。"""
        rows = [
            {"symbol": "000001", "pledge_ratio": 5},
            {"symbol": "000002", "pledge_ratio": 45},  # 高
            {"symbol": "000003", "pledge_ratio": 25},  # 中
            {"symbol": "000004", "pledge_ratio": 55},  # 高
            {"symbol": "000005", "pledge_ratio": 12},  # 低
        ]
        r = pledge_warnings(rows)
        assert r["total"] == 5
        assert r["high_count"] == 2  # 45、55
        assert r["mid_count"] == 1  # 25
        top = r["top"]
        assert [x["pledge_ratio"] for x in top] == [55, 45, 25, 12, 5]  # 降序
        assert all("risk" in x for x in top)
        assert top[0]["risk"] == "极高风险"

    def test_empty_input(self):
        """空输入安全返回。"""
        r = pledge_warnings([])
        assert r["total"] == 0
        assert r["high_count"] == 0
        assert r["mid_count"] == 0
        assert r["top"] == []
