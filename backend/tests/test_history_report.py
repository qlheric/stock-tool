"""历史复盘浏览回归测试：今日未就绪时历史日期仍应正常渲染。"""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_today_pending_but_history_ready():
    """今日复盘未就绪（盘中/凌晨），但 8-18 历史复盘完整可用。"""
    # 今日（可能首次生成慢，data 可能为空——只断言接口 200）
    r_today = client.get("/api/v1/reports/daily")
    assert r_today.status_code == 200
    body_today = r_today.json()
    assert body_today["code"] == 0
    # 8-18 历史复盘（补生成后应完整）
    r_hist = client.get("/api/v1/reports/daily?date=2026-08-18")
    assert r_hist.status_code == 200
    hist = r_hist.json()["data"]
    assert hist["is_ready"] is True, f"8-18 复盘应就绪，实际 {hist.get('is_ready')}"
    assert hist.get("market") is not None
    assert hist.get("forecast") is not None
    assert hist["forecast"].get("is_ready") is True, "8-18 操作预判应就绪"
    # 今日接口正常（data 可能为 null=生成中，非断言点）


def test_history_8_17_still_ok():
    """8-17 历史复盘仍正常（回归）。"""
    r = client.get("/api/v1/reports/daily?date=2026-08-17")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    assert j["data"]["is_ready"] is True
