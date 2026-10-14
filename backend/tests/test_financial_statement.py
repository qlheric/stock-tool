# -*- coding: utf-8 -*-
"""财务报表（balancesheet/cashflow）纯函数单元测试（新工程第二步）。

只测清洗/转换纯逻辑，不碰网络与数据库（防烧 tushare 配额）。
"""
import numpy as np

from app.services.financial_statement_service import (
    _norm_date,
    _norm_float,
    build_bs_rows,
    build_cf_rows,
)


def test_norm_float_guards_nan_inf():
    assert _norm_float(None) is None
    assert _norm_float(float("nan")) is None
    assert _norm_float(np.nan) is None
    assert _norm_float(float("inf")) is None
    assert _norm_float("abc") is None
    assert _norm_float("4.67") == 4.67
    assert _norm_float(17.95) == 17.95


def test_norm_date_formats():
    assert _norm_date("20260630") == "2026-06-30"
    assert _norm_date("2026-06-30") == "2026-06-30"
    assert _norm_date("") == ""
    assert _norm_date(None) == ""


def test_build_bs_rows_normalizes():
    records = [
        {
            "ts_code": "000001.SZ", "end_date": "20260630", "ann_date": "20260815",
            "contract_liab": 100.0, "prepayment": 200.0,
            "adv_receipts": 300.0, "total_assets": 400.0,
        },
        {  # 缺 ts_code → 跳过
            "ts_code": "", "end_date": "20260630", "ann_date": "20260815",
        },
        {  # NaN → None
            "ts_code": "000002.SZ", "end_date": "20260630", "ann_date": "20260815",
            "contract_liab": float("nan"), "prepayment": None,
            "adv_receipts": 300.0, "total_assets": 400.0,
        },
    ]
    rows = build_bs_rows(records)
    assert len(rows) == 2
    r = rows[0]
    assert r["ts_code"] == "000001.SZ"
    assert r["end_date"] == "2026-06-30"
    assert r["ann_date"] == "2026-08-15"
    assert r["contract_liab"] == 100.0
    assert r["total_assets"] == 400.0
    assert rows[1]["contract_liab"] is None  # NaN → None
    assert rows[1]["prepayment"] is None


def test_build_cf_rows_normalizes():
    records = [
        {
            "ts_code": "000001.SZ", "end_date": "20260630", "ann_date": "20260815",
            "c_pay_acq_const_fiolta": 666000000.0, "n_cashflow_act": 215012000000.0,
            "net_profit": 25696000000.0, "free_cashflow": None,
        }
    ]
    rows = build_cf_rows(records)
    assert len(rows) == 1
    r = rows[0]
    assert r["ts_code"] == "000001.SZ"
    assert r["end_date"] == "2026-06-30"
    assert r["ann_date"] == "2026-08-15"
    assert r["c_pay_acq_const_fiolta"] == 666000000.0
    assert r["n_cashflow_act"] == 215012000000.0
    assert r["net_profit"] == 25696000000.0
    assert r["free_cashflow"] is None


def test_build_rows_drops_invalid():
    assert build_bs_rows([{"ts_code": "", "end_date": "20260630", "ann_date": "20260815"}]) == []
    assert build_bs_rows([{"ts_code": "000001.SZ", "end_date": "", "ann_date": "20260815"}]) == []
    assert build_cf_rows([{"ts_code": "000001.SZ", "end_date": "20260630", "ann_date": ""}]) == []
