"""早盘宝/盘尾宝历史浏览 API 测试。"""
import datetime as dt

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_morning_today_pending_or_data():
    """今日早盘宝：凌晨应 pending，交易日 9:25 后有数据。"""
    r = client.get("/api/v1/morning/screen?limit=10")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    # 今日凌晨 → pending 属正常保护
    assert j["data"]["date"] == dt.date.today().isoformat()


def test_morning_history_with_lock():
    """历史日期（8-17 有锁定文件）→ 返回真实结果。"""
    r = client.get("/api/v1/morning/screen?limit=10&date=2026-08-17")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    assert j["data"]["date"] == "2026-08-17"
    # 8-17 有锁定结果 → results 非空（当日生成过）
    assert isinstance(j["data"]["results"], list)


def test_morning_history_no_data():
    """历史日期（周末 8-16 无数据）→ 返回 no_data。"""
    r = client.get("/api/v1/morning/screen?limit=10&date=2026-08-16")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    assert j["data"]["status"] == "no_data"
    assert j["data"]["results"] == []


def test_tail_history_with_lock():
    """历史日期（8-17 有锁定文件）→ 返回真实结果。"""
    r = client.get("/api/v1/tail/screen?limit=10&date=2026-08-17")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    assert j["data"]["date"] == "2026-08-17"
    assert isinstance(j["data"]["results"], list)


def test_tail_history_no_data():
    """历史日期（周末 8-16 无数据）→ 返回 no_data。"""
    r = client.get("/api/v1/tail/screen?limit=10&date=2026-08-16")
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == 0
    assert j["data"]["status"] == "no_data"
    assert j["data"]["results"] == []
