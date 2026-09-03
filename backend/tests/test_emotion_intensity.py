"""情绪强度计测试（任务17，2026-09-03）：信号映射 / 加权合成 / 三档收紧边界 / 降级路径。

纯函数测试，不打网络：三个 _map_* 归一化 + _compose_intensity 合成 + _apply_tail_tighten
三档全部离线；calc_emotion_intensity 降级路径打桩 calc_emotion，验证「取数失败绝不伪装成 0」
语义（信号缺失 → 重加权 + degraded，引擎挂 → None 放行）。
"""
import pytest

from app.services import emotion_service as es
from app.services.tail_service import _apply_tail_tighten


# ---------- 信号归一化（分段映射） ----------

@pytest.mark.parametrize(
    "rate,expected",
    [(None, None), (40, 100.0), (30, 80.0), (20, 60.0), (15, 40.0), (10, 25.0), (9, 10.0), (0, 10.0)],
)
def test_map_promo_1to2(rate, expected):
    assert es._map_promo_1to2(rate) == expected


@pytest.mark.parametrize(
    "up,down,expected",
    [(None, None, None), (0, 0, None),
     (70, 30, 100.0), (60, 40, 80.0), (50, 50, 60.0), (40, 60, 40.0), (30, 70, 20.0), (20, 80, 0.0)],
)
def test_map_breadth(up, down, expected):
    assert es._map_breadth(up, down) == expected


@pytest.mark.parametrize(
    "limit_down,expected",
    [(None, None), (5, 100.0), (6, 80.0), (10, 80.0), (11, 60.0), (20, 60.0),
     (21, 30.0), (50, 30.0), (51, 10.0), (100, 10.0), (101, 0.0)],
)
def test_map_big_face(limit_down, expected):
    assert es._map_big_face(limit_down) == expected


# ---------- 加权合成 + 降级重加权 ----------

def test_compose_full_signals():
    c = es._compose_intensity({"emotion": 50, "promo_1to2": 100, "breadth": 80, "big_face": 60})
    assert c["intensity"] == pytest.approx(67.0)  # 50*.4 + 100*.2 + 80*.15 + 60*.25
    assert c["degraded"] is False
    assert set(c["available_signals"]) == {"emotion", "promo_1to2", "breadth", "big_face"}


def test_compose_partial_reweights():
    c = es._compose_intensity({"emotion": 40, "big_face": 80})
    # (40*.4 + 80*.25) / .65 = 36/.65 ≈ 55.38 → 55.4
    assert c["intensity"] == pytest.approx(55.4)
    assert c["degraded"] is True
    assert set(c["available_signals"]) == {"emotion", "big_face"}


def test_compose_all_missing_returns_none():
    assert es._compose_intensity({}) is None
    assert es._compose_intensity(
        {"emotion": None, "promo_1to2": None, "breadth": None, "big_face": None}
    ) is None


# ---------- 三档收紧边界（40/25/15） ----------

def _fused(n=10):
    # composite_score 100 → 10 递减
    return [{"composite_score": 100 - i * 10} for i in range(n)]


def test_tighten_normal():
    res, tighten = _apply_tail_tighten(_fused(), 10, {"intensity": 45})
    assert len(res) == 10 and tighten is None


def test_tighten_soft():
    res, tighten = _apply_tail_tighten(_fused(), 10, {"intensity": 30})
    assert len(res) == 5 and tighten["level"] == "soft"


def test_tighten_mid_filters_high_score():
    res, tighten = _apply_tail_tighten(_fused(), 10, {"intensity": 20})
    assert tighten["level"] == "mid"
    assert 0 < len(res) <= 3
    assert all(r["composite_score"] >= 75 for r in res)


def test_tighten_hard_blocks():
    res, tighten = _apply_tail_tighten(_fused(), 10, {"intensity": 10})
    assert res == [] and tighten["level"] == "hard"


def test_tighten_none_degrades_to_normal():
    res, tighten = _apply_tail_tighten(_fused(), 10, None)
    assert len(res) == 10 and tighten is None


# ---------- calc_emotion_intensity 降级路径 ----------

def test_intensity_engine_down_returns_none(monkeypatch):
    monkeypatch.setattr(es, "calc_emotion", lambda trade_date=None: {"error": "无 K 线数据"})
    assert es.calc_emotion_intensity("2026-09-03") is None


def test_intensity_single_signal_not_disguised_as_zero(monkeypatch):
    # 只有情绪分可得（乐咕失败 + 无晋级率），强度=情绪分、degraded=True，绝不伪装 0
    monkeypatch.setattr(es, "calc_emotion", lambda trade_date=None: {
        "emotion_score": 32.0, "emotion_phase": "退潮",
        "up_count": None, "down_count": None, "limit_down_count": None,
        "official_tier_promotion": {},
    })
    r = es.calc_emotion_intensity("2026-09-03")
    assert r is not None
    assert r["intensity"] == pytest.approx(32.0)
    assert r["degraded"] is True
    assert r["available_signals"] == ["emotion"]
