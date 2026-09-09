# -*- coding: utf-8 -*-
"""财务因子纯函数单元测试（任务13）。

只测清洗/去重/IC 统计纯逻辑，不碰网络与数据库（防烧 tushare 配额）；
网络验证用 scripts/fetch_financial_factors.py + scripts/ic_check_financial.py 手工执行。
"""
import numpy as np

from app.services.financial_factor_service import (
    _month_end_days,
    _norm_date,
    _norm_float,
    build_factor_rows,
    dedup_latest_ann,
    ic_summary,
    latest_comp_type,
    spearman_ic,
)


def test_norm_float_guards_nan_inf():
    assert _norm_float(None) is None
    assert _norm_float(float("nan")) is None
    assert _norm_float(np.nan) is None
    assert _norm_float(float("inf")) is None
    assert _norm_float("abc") is None
    assert _norm_float("4.67") == 4.67
    assert _norm_float(17.9543) == 17.9543


def test_norm_date_formats():
    assert _norm_date("20260630") == "2026-06-30"
    assert _norm_date("2026-06-30") == "2026-06-30"
    assert _norm_date("") == ""
    assert _norm_date(None) == ""


def test_dedup_latest_ann_keeps_latest():
    records = [
        {"ts_code": "000001.SZ", "end_date": "20251231", "ann_date": "20260321", "roe": 4.0},
        {"ts_code": "000001.SZ", "end_date": "20251231", "ann_date": "20260401", "roe": 4.2},
        {"ts_code": "000001.SZ", "end_date": "20250930", "ann_date": "20251025", "roe": 3.8},
    ]
    out = dedup_latest_ann(records)
    assert len(out) == 2
    by_end = {r["end_date"]: r for r in out}
    assert by_end["20251231"]["ann_date"] == "20260401"
    assert by_end["20251231"]["roe"] == 4.2


def test_build_factor_rows_guards_finance_margin():
    records = [
        {
            "ts_code": "000001.SZ", "end_date": "20251231", "ann_date": "20260321",
            "roe": 4.67, "grossprofit_margin": None, "netprofit_margin": 36.38,
            "dt_netprofit_yoy": 2.8, "debt_to_assets": 90.9,
        }
    ]
    rows = build_factor_rows(records, comp_type=2)
    assert len(rows) == 1
    r = rows[0]
    assert r["ts_code"] == "000001.SZ"
    assert r["end_date"] == "2025-12-31"
    assert r["ann_date"] == "2026-03-21"
    assert r["comp_type"] == 2
    assert r["roe"] == 4.67
    assert r["grossprofit_margin"] is None  # 金融股毛利率 None 守卫
    assert r["debt_to_assets"] == 90.9


def test_latest_comp_type_takes_max_ann_date():
    records = [
        {"ts_code": "000001.SZ", "end_date": "20250930", "ann_date": "20251025", "comp_type": 2},
        {"ts_code": "000001.SZ", "end_date": "20251231", "ann_date": "20260401", "comp_type": 4},
        {"ts_code": "000001.SZ", "end_date": "20251231", "ann_date": "20260321", "comp_type": 2},
    ]
    assert latest_comp_type(records) == 4  # 显式取最大 ann_date 那条，不依赖源端顺序


def test_latest_comp_type_defaults_and_guards_bad_values():
    assert latest_comp_type([]) == 1  # 空列表默认 1（一般工商业）
    assert latest_comp_type(None) == 1
    assert latest_comp_type([{"ann_date": "", "comp_type": 2}]) == 1  # 空 ann_date 跳过
    assert latest_comp_type([{"ann_date": "20260401", "comp_type": None}]) == 1  # 缺失 comp_type 回退
    assert latest_comp_type([{"ann_date": "20260401", "comp_type": "x"}]) == 1  # 坏值回退


def test_spearman_ic_monotonic_and_reverse():
    x = [1, 2, 3, 4, 5]
    assert abs(spearman_ic(x, [10, 20, 30, 40, 50]) - 1.0) < 1e-9
    assert abs(spearman_ic(x, [50, 40, 30, 20, 10]) + 1.0) < 1e-9


def test_spearman_ic_constant_or_small_returns_none():
    assert spearman_ic([1, 2, 3, 4], [5, 5, 5, 5]) is None  # 收益全同，秩无变化
    assert spearman_ic([1, 2], [3, 4]) is None              # 样本 < 3


def test_ic_summary_known_values():
    s = ic_summary([0.1, 0.2, 0.3, 0.4])
    assert s["n"] == 4
    assert abs(s["mean"] - 0.25) < 1e-9
    assert abs(s["std"] - 0.1290994) < 1e-6
    assert abs(s["ir"] - 0.25 / 0.1290994) < 1e-6
    assert s["t"] is not None and s["p"] is not None
    assert abs(s["t"] - 3.8729833) < 1e-4


def test_ic_summary_empty_and_single():
    assert ic_summary([])["n"] == 0
    s1 = ic_summary([0.3])
    assert s1["n"] == 1 and s1["mean"] == 0.3 and s1["std"] == 0.0 and s1["ir"] is None


def test_month_end_days():
    days = ["2026-01-15", "2026-01-30", "2026-02-02", "2026-02-28", "2026-03-01", "2026-03-31"]
    assert _month_end_days(days) == ["2026-01-30", "2026-02-28", "2026-03-31"]
