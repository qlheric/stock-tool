# -*- coding: utf-8 -*-
"""实盘成交导入通道（A7）单测 —— 2026-12-16。"""
from __future__ import annotations

import pytest

from app.services import real_trade_import as imp


def test_parse_csv_chinese_headers():
    csv_text = (
        "\ufeff成交日期,证券代码,买卖方向,成交价,成交数量,备注\n"
        "2026-12-16,600519,买入,1500.5,100,建仓\n"
        "\n"
        "20261216,000001,证券卖出,10.2,200,止盈\n"
    )
    rows = imp.parse_csv(csv_text)
    assert len(rows) == 2
    assert rows[0] == {"trade_date": "2026-12-16", "code": "600519", "action": "buy",
                       "price": 1500.5, "qty": 100, "reason": "建仓"}
    assert rows[1]["action"] == "sell" and rows[1]["trade_date"] == "2026-12-16"


def test_normalize_date_forms():
    for v in ("20261216", "2026-12-16", "2026/12/16", "2026-12-16 10:30:00"):
        assert imp.normalize_date(v) == "2026-12-16"
    with pytest.raises(ValueError):
        imp.normalize_date("2026-13-40")


def test_bad_rows_raise():
    with pytest.raises(ValueError):
        imp.normalize_action("划转")
    with pytest.raises(ValueError):
        imp.normalize_row({"成交日期": "2026-12-16", "证券代码": "600519", "买卖方向": "买入",
                           "成交价": "-1", "成交数量": "100"})


def test_import_dry_run_counts_and_dedupes(monkeypatch):
    from app.services import stock_service

    monkeypatch.setattr(stock_service, "resolve_ts_code",
                        lambda c: "600519.SH" if str(c) == "600519" else None)
    rows = [
        {"trade_date": "2099-01-01", "code": "600519", "action": "buy", "price": 1500.5, "qty": 100},
        {"trade_date": "2099-01-01", "code": "600519", "action": "buy", "price": 1500.5, "qty": 100},
        {"trade_date": "2099-01-01", "code": "999999", "action": "buy", "price": 1.0, "qty": 100},
    ]
    res = imp.import_trades(rows, dry_run=True)
    assert res["dry_run"] is True
    assert res["total"] == 3 and res["imported"] == 1 and res["skipped"] == 1
    assert any("未找到股票" in e for e in res["errors"])
