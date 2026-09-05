"""Tushare 适配器单元测试（D9，2026-08-30）。

只测纯逻辑与配置状态，不发起网络调用（免费档 1 次/小时限频，
全量回归跑网络调用会烧配额——网络验证用 scripts/tushare_probe.py 手工执行）。
"""
import pytest

from app.collectors.tushare_adapter import _denorm_date, _norm_date, get_adapter


def test_norm_date():
    assert _norm_date("2026-08-28") == "20260828"
    assert _norm_date("20260828") == "20260828"
    assert _norm_date("") == ""


def test_denorm_date():
    assert _denorm_date("20260828") == "2026-08-28"
    assert _denorm_date("") == ""


def test_adapter_available():
    ad = get_adapter()
    # token 已配置（.env）时可用；未配置时返回 None（降级路径）
    if ad is None:
        pytest.skip("未配置 tushare_token")
    assert ad.available is True


def test_api_patches_https(monkeypatch):
    """任务20：_api() 会把 tushare 端点 monkey-patch 为 https，防 token 明文嗅探。"""
    import tushare as ts
    from tushare.pro import client as _ts_client
    from app.collectors.tushare_adapter import TushareAdapter

    ad = TushareAdapter()
    ad._available = True  # 绕过 token 检查（不读 .env）
    # 不真调 set_token/pro_api（避免写 token 缓存 / 发请求），只验证 patch 生效
    monkeypatch.setattr(ts, "set_token", lambda _token: None)
    monkeypatch.setattr(ts, "pro_api", lambda *a, **k: None)

    ad._api()

    assert _ts_client.DataApi._DataApi__http_url == "https://api.waditu.com/dataapi"
