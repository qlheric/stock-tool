"""direction_filter 单测（2026-09-11 DSH 立）"""
import pytest

from app.services.direction_filter import (
    DirectionFilterConfig,
    apply_direction_filter,
    compute_turn_proxy,
    cross_section_pct,
    direction_score_bonus,
)


def test_compute_turn_proxy_basic():
    vols = [100.0] * 59 + [200.0]          # 当日量是过去 60 日均量的 1.0066 倍? 用精确断言
    tp = compute_turn_proxy(vols, window=60)
    assert tp == pytest.approx(200.0 / ((100.0 * 59 + 200.0) / 60))


def test_compute_turn_proxy_insufficient_history():
    assert compute_turn_proxy([100.0] * 10, window=60) is None
    assert compute_turn_proxy([], window=60) is None
    assert compute_turn_proxy([0.0] * 60, window=60) is None      # 均量为 0 视为无效
    assert compute_turn_proxy([100.0] * 59 + [None], window=60) is None


def test_cross_section_pct_ranking_and_ties():
    pct = cross_section_pct({"a": 1.0, "b": 2.0, "c": 3.0})
    assert pct["a"] == 0.0 and pct["c"] == 1.0 and pct["b"] == 0.5
    # 并列取平均秩
    pct2 = cross_section_pct({"a": 1.0, "b": 1.0, "c": 5.0})
    assert pct2["a"] == pct2["b"] == 0.25 and pct2["c"] == 1.0
    # 单只票 → 0.5（不误判为极端）
    assert cross_section_pct({"only": 9.9}) == {"only": 0.5}
    assert cross_section_pct({"a": None}) == {}


def test_filter_excludes_top_turnover():
    cands = [{"ts_code": "A", "score": 80}, {"ts_code": "B", "score": 70},
             {"ts_code": "C", "score": 60}, {"ts_code": "D", "score": 50},
             {"ts_code": "E", "score": 40}]
    turns = {"A": 1.0, "B": 1.5, "C": 2.0, "D": 3.0, "E": 5.0}     # E 量能最高
    res = apply_direction_filter(cands, turns, DirectionFilterConfig(pct_cap=0.80))
    kept = {r["ts_code"] for r in res["kept"]}
    assert "E" not in kept and res["stats"]["n_excluded"] == 1
    assert res["excluded"][0]["ts_code"] == "E"
    assert "分位" in res["excluded_reasons"]["E"]


def test_filter_passes_through_when_disabled_or_empty():
    cands = [{"ts_code": "A", "score": 1}]
    res = apply_direction_filter(cands, {"A": 9.9}, DirectionFilterConfig(enabled=False))
    assert res["stats"]["enabled"] is False and res["stats"]["n_excluded"] == 0
    assert res["kept"][0]["score_adj"] == 1
    res2 = apply_direction_filter([], {})
    assert res2["stats"]["n_in"] == 0


def test_insufficient_data_passes_through():
    """数据不足的票不得被剔除（防误杀），但需打标。"""
    cands = [{"ts_code": "A", "score": 10}, {"ts_code": "B", "score": 20},
             {"ts_code": "C", "score": 30}]
    turns = {"A": 1.0, "C": 3.0}                       # B 无数据
    res = apply_direction_filter(cands, turns)
    assert "B" in {r["ts_code"] for r in res["kept"]}
    b = [r for r in res["kept"] if r["ts_code"] == "B"][0]
    assert b["dir_insufficient"] is True and b["dir_pct"] is None
    assert res["stats"]["n_insufficient"] == 1


def test_soft_weight_moves_score_toward_low_turnover():
    """软加权后：低量能票 score_adj 提升、高量能票被压。"""
    cands = [{"ts_code": "LOW", "score": 50}, {"ts_code": "HIGH", "score": 50}]
    turns = {"LOW": 1.0, "HIGH": 5.0}
    res = apply_direction_filter(cands, turns, DirectionFilterConfig(pct_cap=1.0, soft_weight=1.0))
    got = {r["ts_code"]: r["score_adj"] for r in res["kept"]}
    assert got["LOW"] > got["HIGH"]
    # 原始 score 不被篡改（可审计）
    assert all(r["score"] == 50 for r in res["kept"])


def test_direction_score_bonus_shape():
    bonus = direction_score_bonus({"a": 1.0, "b": 2.0, "c": 3.0}, weight=0.5)
    assert bonus["a"] > bonus["c"]
    assert pytest.approx(sum(bonus.values()), abs=1e-9) == 0.0     # z 之和为 0
