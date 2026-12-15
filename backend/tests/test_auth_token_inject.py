"""首页口令注入的访问面测试（2026-12-16 全量审查安全修复）。

原实现：任何 GET / 都把 settings.access_token 写进 HTML（服务监听 0.0.0.0）
⇒ 局域网任意人打开首页即拿到口令。修复后：只对回环请求（127.0.0.1 / ::1 / localhost）注入。
"""
import pytest
from fastapi.testclient import TestClient

import app.main as main

TOKEN = "TESTTOKEN_abc123"


def test_loopback_host_helper():
    assert main._client_host_is_loopback("127.0.0.1") is True
    assert main._client_host_is_loopback("::1") is True
    assert main._client_host_is_loopback("localhost") is True
    assert main._client_host_is_loopback("192.168.1.9") is False
    assert main._client_host_is_loopback("") is False
    assert main._client_host_is_loopback(None) is False


def test_loopback_request_gets_token(monkeypatch):
    """回环请求：首页照旧自动登录取口令（保住老大 09-29 的“打开即已登录”）。"""
    if not main.FRONTEND_DIST.exists():
        pytest.skip("no frontend dist")
    monkeypatch.setattr(main.settings, "access_token", TOKEN)
    client = TestClient(main.app, client=("127.0.0.1", 50000))
    resp = client.get("/")
    assert resp.status_code == 200
    assert TOKEN in resp.text


def test_lan_request_gets_no_token(monkeypatch):
    """局域网来源：首页 HTML 里不能出现口令（本次修复的核心断言）。"""
    if not main.FRONTEND_DIST.exists():
        pytest.skip("no frontend dist")
    monkeypatch.setattr(main.settings, "access_token", TOKEN)
    client = TestClient(main.app, client=("192.168.1.9", 50000))
    resp = client.get("/")
    assert resp.status_code == 200
    assert TOKEN not in resp.text
