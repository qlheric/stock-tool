# -*- coding: utf-8 -*-
"""业绩披露（forecast/express）纯函数单元测试（Beta 4.0 step①）。

只测清洗/转换纯逻辑，不碰网络与数据库（防烧 tushare 配额）；
网络验证用 scripts/fetch_forecast_express.py 手工执行。
"""
import numpy as np

from app.services.financial_disclosure_service import (
    _norm_date,
    _norm_float,
    build_express_rows,
    build_forecast_rows,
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
    assert _norm_date("20260930") == "2026-09-30"
    assert _norm_date("2026-09-30") == "2026-09-30"
    assert _norm_date("") == ""
    assert _norm_date(None) == ""


def test_build_forecast_rows_normalizes_and_drops_invalid():
    records = [
        {  # 有效：预告净利区间 + 变动幅度 + 类型
            "ts_code": "000791.SZ", "end_date": "20260930", "ann_date": "20261014",
            "type": "略减", "p_change_min": -10.99, "p_change_max": -9.09,
            "net_profit_min": 140800.0, "net_profit_max": 143800.0,
            "last_parent_net": 158177.07, "first_ann_date": "20261014", "update_flag": "0",
        },
        {  # 缺 ts_code → 跳过
            "ts_code": "", "end_date": "20260930", "ann_date": "20261014",
            "type": "预增", "update_flag": "0",
        },
        {  # 缺 end_date → 跳过
            "ts_code": "002436.SZ", "end_date": "", "ann_date": "20261014",
            "type": "预增", "update_flag": "0",
        },
        {  # NaN 净利 → None
            "ts_code": "002436.SZ", "end_date": "20260930", "ann_date": "20261014",
            "type": "预增", "p_change_min": float("nan"), "p_change_max": 227.02,
            "net_profit_min": None, "net_profit_max": 43000.0,
            "last_parent_net": 13149.14, "first_ann_date": "20261014", "update_flag": "0",
        },
    ]
    rows = build_forecast_rows(records)
    assert len(rows) == 2
    r = rows[0]
    assert r["ts_code"] == "000791.SZ"
    assert r["end_date"] == "2026-09-30"
    assert r["ann_date"] == "2026-10-14"
    assert r["first_ann_date"] == "2026-10-14"
    assert r["type"] == "略减"
    assert r["p_change_min"] == -10.99
    assert r["net_profit_min"] == 140800.0
    assert r["update_flag"] == "0"
    # NaN 记录：p_change_min 被置 None
    assert rows[1]["p_change_min"] is None
    assert rows[1]["p_change_max"] == 227.02


def test_build_express_rows_normalizes():
    records = [
        {
            "ts_code": "300747.SZ", "end_date": "20260930", "ann_date": "20261014",
            "revenue": 2934436900.0, "operate_profit": 261654400.0,
            "total_profit": 260236500.0, "n_income": 256967500.0,
            "total_assets": 5517227200.0, "total_hldr_eqy_exc_min_int": 3639747000.0,
            "diluted_eps": 0.4576, "diluted_roe": 7.25, "yoy_net_profit": 122992900.0,
            "bps": float("nan"), "update_flag": "0",
        }
    ]
    rows = build_express_rows(records)
    assert len(rows) == 1
    r = rows[0]
    assert r["ts_code"] == "300747.SZ"
    assert r["end_date"] == "2026-09-30"
    assert r["ann_date"] == "2026-10-14"
    assert r["revenue"] == 2934436900.0
    assert r["n_income"] == 256967500.0
    assert r["diluted_eps"] == 0.4576
    assert r["diluted_roe"] == 7.25
    assert r["bps"] is None  # NaN → None
    assert r["update_flag"] == "0"


def test_build_express_rows_drops_invalid():
    records = [
        {"ts_code": "300747.SZ", "end_date": "20260930", "ann_date": "", "revenue": 1.0},
        {"ts_code": "", "end_date": "20260930", "ann_date": "20261014", "revenue": 1.0},
    ]
    assert build_express_rows(records) == []
