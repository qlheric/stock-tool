"""历史复盘浏览回归测试：历史日期走**真生成**，须含真实 market 数据（不只 is_ready）。

原版断言对象是磁盘缓存 JSON，而 `report_service.generate_report` 对任何历史日期
无条件 `is_ready: True`（report_service.py:118-121）⇒ 恒真，测了等于没测。
改为直接调 `generate_report(date=...)`（不经磁盘缓存、不走路由），断言 market 具体字段。
"""
from fastapi.testclient import TestClient

from app.main import app
from app.services.report_service import generate_report

client = TestClient(app)


def _assert_market_ok(report: dict, date: str) -> None:
    """断言报告 market 的**具体字段**（生成失败/退回空壳时必须红）。"""
    assert report["is_ready"] is True, f"{date} 复盘应就绪，实际 {report.get('is_ready')} {report.get('reason')}"
    market = report["market"]
    assert market is not None, f"{date} market 不应为 None（生成路径未产出市场概览）"
    assert len(market["indexes"]) >= 1, f"{date} 应有主要指数，实际 {market.get('indexes')}"
    assert {"up", "down", "limit_up", "limit_down"} <= set(market["breadth"]), market.get("breadth")
    assert isinstance(market["temperature"], dict) and market["temperature"], market.get("temperature")


def test_today_pending_but_history_ready():
    """今日复盘未就绪（盘中/凌晨）不影响历史；8-18 历史复盘走真生成、market 字段齐备。"""
    # 今日接口可能首次生成慢，data 可为空——只断言接口 200
    r_today = client.get("/api/v1/reports/daily")
    assert r_today.status_code == 200
    assert r_today.json()["code"] == 0
    # 8-18 历史复盘：真生成（不经磁盘缓存），断言 market 具体字段
    report = generate_report(date="2026-08-18")
    _assert_market_ok(report, "2026-08-18")
    assert report["forecast"] is not None
    assert report["forecast"].get("is_ready") is True, "8-18 操作预判应就绪"


def test_history_8_17_still_ok():
    """8-17 历史复盘仍正常（回归）：同样走真生成并断言 market 具体字段。"""
    _assert_market_ok(generate_report(date="2026-08-17"), "2026-08-17")
