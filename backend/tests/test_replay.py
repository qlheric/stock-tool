"""回放引擎 + 回测框架纯函数测试（任务12，2026-09-01）。

只测纯逻辑（切分/评估/次新股口径/报告渲染），不碰数据库与网络——
回放全流程用 scripts 或手动试跑（回放批量会读生产库，测试环境不跑全量）。
"""
from types import SimpleNamespace

import pytest

from app.services.backtest_framework import evaluate_records, render_report, split_dates
from app.services.replay_service import _is_new_stock_asof


def _rec(**kw):
    base = {"pct_1d": None, "pct_3d": None, "pct_5d": None}
    base.update(kw)
    return SimpleNamespace(**base)


def test_split_dates_chronological():
    dates = [f"2026-08-{d:02d}" for d in range(17, 27)]  # 10 天
    train, test = split_dates(dates, test_ratio=0.3)
    assert len(test) == 3
    assert train + test == dates  # 顺序不被打乱（时序样本外）
    assert test == dates[-3:]


def test_split_dates_empty_and_min_one():
    assert split_dates([]) == ([], [])
    train, test = split_dates(["a"], test_ratio=0.3)
    assert train == [] and test == ["a"]  # 样本太少时至少留 1 个测试


def test_evaluate_records_breakout():
    # screener_breakout → short_mid → eval_field=pct_3d / hit_field=pct_3d / 阈值 3%
    recs = [_rec(pct_3d=4.0), _rec(pct_3d=3.0), _rec(pct_3d=-2.0), _rec(pct_3d=5.0)]
    r = evaluate_records(recs, "screener_breakout")
    assert r["n"] == 4
    assert r["win_rate"] == 75.0            # 3 正 / 4
    assert r["payoff"] == 2.0               # 均盈 4.0 / 均亏 2.0
    assert r["avg"] == 2.5                  # (4+3-2+5)/4
    assert r["hit_rate"] == 75.0            # ≥3% 的 3 个


def test_evaluate_records_no_losses():
    recs = [_rec(pct_3d=2.0), _rec(pct_3d=1.0)]
    r = evaluate_records(recs, "screener_breakout")
    assert r["win_rate"] == 100.0
    assert r["payoff"] is None  # 无亏损样本，盈亏比无定义


def test_evaluate_records_empty():
    r = evaluate_records([], "screener_breakout")
    assert r["n"] == 0 and r["win_rate"] is None


def test_is_new_stock_asof_no_future_leak():
    stock = SimpleNamespace(list_date="2026-01-01")
    assert _is_new_stock_asof(stock, "2026-02-01") is True   # 回放日 31 天 → 次新
    assert _is_new_stock_asof(stock, "2026-05-01") is False  # 回放日 120 天 → 非次新


def test_render_report_smoke():
    bt = {
        "train_dates": ["2026-08-17"], "test_dates": ["2026-08-18"],
        "results": {
            "screener_breakout": {
                "horizon": "short_mid",
                "train": {"n": 1, "win_rate": 100.0, "hit_rate": 100.0},
                "test": {"n": 1, "win_rate": 0.0, "hit_rate": 0.0, "payoff": 1.5, "avg": -1.0},
            }
        },
    }
    md = render_report(bt)
    assert "回测评估报告" in md and "screener_breakout" in md
