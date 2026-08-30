"""测试公共环境：关闭鉴权 + 清理推送去重缓存（避免跨测试污染）。"""
import pytest

from app.core.config import settings
from app.services import push_service


@pytest.fixture(autouse=True)
def _test_env():
    # 测试直接调 API：.env 已配置 access_token，不改则全部 401
    settings.access_token = ""
    # 推送去重缓存是模块级 dict，跨测试共享会导致同 title 被误判去重
    push_service._push_cache.clear()
    yield
    push_service._push_cache.clear()
