"""早盘宝情绪闸门测试（D8①，2026-08-30）：冰点/退潮拦截、正常/异常放行。"""
import pytest

from app.services import morning_service
from app.services.morning_service import _emotion_gate


@pytest.fixture
def _no_network(monkeypatch):
    """情绪闸门内部 local import calc_emotion → 用 monkeypatch 打桩。"""

    def _patch(phase=None, score=None, raise_exc=None):
        def _fake_calc(trade_date=None):
            if raise_exc is not None:
                raise raise_exc
            return {"emotion_phase": phase, "emotion_score": score}

        import app.services.emotion_service as es

        monkeypatch.setattr(es, "calc_emotion", _fake_calc)

    return _patch


def test_gate_block_on_freezing(_no_network):
    _no_network(phase="冰点", score=18.0)
    r = _emotion_gate("2026-08-31")
    assert r is not None
    assert r["status"] == "emotion_blocked"
    assert r["emotion_phase"] == "冰点"
    assert r["results"] == []
    # 情绪明细透传（豆包建议 4，2026-08-31）：字段存在
    assert "limit_up_count" in r and "limit_down_count" in r and "prev_limit_up_avg_pct" in r


def test_gate_block_on_fading(_no_network):
    _no_network(phase="退潮", score=32.0)
    r = _emotion_gate("2026-08-31")
    assert r is not None
    assert r["status"] == "emotion_blocked"


def test_gate_pass_on_normal(_no_network):
    _no_network(phase="震荡", score=55.0)
    assert _emotion_gate("2026-08-31") is None
    _no_network(phase="回暖", score=60.0)
    assert _emotion_gate("2026-08-31") is None
    _no_network(phase="高潮", score=80.0)
    assert _emotion_gate("2026-08-31") is None


def test_gate_pass_on_emotion_service_failure(_no_network):
    """情绪服务异常时放行（不阻断选股），只记日志。"""
    _no_network(raise_exc=RuntimeError("模拟情绪服务挂掉"))
    assert _emotion_gate("2026-08-31") is None
