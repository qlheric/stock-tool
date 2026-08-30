"""进化权重闭环测试：apply_evolution_weight 统一入口 + 复盘达标进度段。"""
from unittest.mock import patch

from app.services.master_strategy_service import apply_evolution_weight


def _items():
    return [
        {"symbol": "A", "score": 80.0},
        {"symbol": "B", "score": 70.0},
        {"symbol": "C", "score": 60.0},
    ]


def test_weight_strong_multiplies_score():
    with patch("app.services.master_strategy_service.get_strategy_weight", return_value=1.3):
        out = apply_evolution_weight(_items(), "tail", score_key="score")
    assert [x["score"] for x in out] == [104.0, 91.0, 78.0]
    assert all(x["weight"] == 1.3 for x in out)
    # 排序保持降序
    assert out[0]["symbol"] == "A"


def test_weight_observe_reduces_score():
    with patch("app.services.master_strategy_service.get_strategy_weight", return_value=0.8):
        out = apply_evolution_weight(_items(), "morning", score_key="score")
    assert [x["score"] for x in out] == [64.0, 56.0, 48.0]


def test_weight_eliminated_returns_empty():
    with patch("app.services.master_strategy_service.get_strategy_weight", return_value=0.3):
        out = apply_evolution_weight(_items(), "tail", score_key="score")
    assert out == []


def test_weight_default_unchanged():
    # 无权重表时回退 1.0
    out = apply_evolution_weight(_items(), "tail", score_key="score")
    assert [x["score"] for x in out] == [80.0, 70.0, 60.0]


def test_weight_none_score_kept():
    items = [{"symbol": "A", "score": 80.0}, {"symbol": "B", "score": None}]
    with patch("app.services.master_strategy_service.get_strategy_weight", return_value=1.3):
        out = apply_evolution_weight(items, "tail", score_key="score")
    assert out[0]["score"] == 104.0
    assert out[1]["score"] is None


def test_review_text_contains_goal_progress():
    """复盘推送文本含【6️⃣ 达标进度】段（年度收益 + 策略胜率）。"""
    from app.services.review_push_service import build_review_text

    t = build_review_text()
    assert "【6️⃣ 达标进度】" in t
    assert "目标 80% 达标" in t
    assert "策略胜率" in t
