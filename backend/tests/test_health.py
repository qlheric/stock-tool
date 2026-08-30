"""健康检查接口冒烟测试。"""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import FRONTEND_DIST, app

client = TestClient(app)


def test_health_ok():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "ok"
    assert body["data"]["db"] == "ok"


def test_root():
    """根路径：有前端构建产物时返回页面，否则返回 API JSON。"""
    resp = client.get("/")
    assert resp.status_code == 200
    if FRONTEND_DIST.exists():
        assert resp.headers["content-type"].startswith("text/html")
    else:
        assert "docs" in resp.json()
