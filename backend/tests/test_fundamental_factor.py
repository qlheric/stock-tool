# -*- coding: utf-8 -*-
"""业绩验证因子纯函数单元测试（新工程攻坚）。只测因子计算，不碰 DB。"""
from app.services.fundamental_factor_service import (
    _qidx,
    _qoq,
    _ratio,
    _surprise_yoy,
    _yoy,
)


def test_surprise_yoy():
    assert _surprise_yoy(10.0, 20.0) == 15.0
    assert _surprise_yoy(None, 20.0) == 20.0
    assert _surprise_yoy(10.0, None) == 10.0
    assert _surprise_yoy(None, None) is None


def test_ratio_guards_zero():
    assert _ratio(10.0, 2.0) == 5.0
    assert _ratio(10.0, 0) is None
    assert _ratio(None, 2.0) is None
    assert _ratio(10.0, None) is None


def test_yoy():
    assert _yoy(120.0, 100.0) == 20.0
    assert _yoy(None, 100.0) is None
    assert _yoy(120.0, 0) is None


def test_qoq():
    assert _qoq(35.5, 30.0) == 5.5
    assert _qoq(None, 30.0) is None


def test_qidx_quarters():
    assert _qidx("2025-03-31") == 2025 * 4 + 1
    assert _qidx("2025-06-30") == 2025 * 4 + 2
    assert _qidx("2025-09-30") == 2025 * 4 + 3
    assert _qidx("2025-12-31") == 2025 * 4 + 4
    # 跨年：2025Q4 → 2026Q1 = +1
    assert _qidx("2026-03-31") - _qidx("2025-12-31") == 1
