# -*- coding: utf-8 -*-
"""一致预期纯函数单元测试（新工程第二步）。只测清洗/转换，不碰网络。"""
import numpy as np

from app.services.consensus_service import _norm_float, build_consensus_rows


def test_norm_float_guards_nan_inf():
    assert _norm_float(None) is None
    assert _norm_float(float("nan")) is None
    assert _norm_float(np.nan) is None
    assert _norm_float("abc") is None
    assert _norm_float("839.87") == 839.87


def test_build_consensus_rows_normalizes():
    records = [
        {"年度": "2026", "预测机构数": 46, "最小值": 808.8, "均值": 839.87, "最大值": 887.21},
        {"年度": "2027", "预测机构数": 45, "最小值": 840.43, "均值": 888.83, "最大值": 947.79},
    ]
    rows = build_consensus_rows(records, "600519.SH", "2026-10-14")
    assert len(rows) == 2
    r = rows[0]
    assert r["ts_code"] == "600519.SH"
    assert r["year"] == "2026"
    assert r["trade_date"] == "2026-10-14"
    assert r["forecast_np"] == 839.87
    assert r["forecast_np_min"] == 808.8
    assert r["forecast_np_max"] == 887.21
    assert r["n_institution"] == 46


def test_build_consensus_rows_drops_invalid():
    assert build_consensus_rows([{"年度": "", "均值": 1.0}], "600519.SH", "2026-10-14") == []
    assert build_consensus_rows([], "600519.SH", "2026-10-14") == []
