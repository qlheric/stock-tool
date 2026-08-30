"""腾讯日K适配器纯函数测试（市场前缀 / 行解析）。"""
from app.collectors.tencent_kline_adapter import market_prefix, parse_row


class TestMarketPrefix:
    def test_sh(self):
        assert market_prefix("600519") == "sh"
        assert market_prefix("900901") == "sh"

    def test_sz(self):
        assert market_prefix("000001") == "sz"
        assert market_prefix("300750") == "sz"
        assert market_prefix("159915") == "sz"

    def test_bj(self):
        assert market_prefix("920000") == "bj"
        assert market_prefix("830001") == "bj"
        assert market_prefix("430047") == "bj"

    def test_explicit(self):
        assert market_prefix("sh600519") == "sh"
        assert market_prefix("SZ000001") == "sz"
        assert market_prefix("bj920982") == "bj"


class TestParseRow:
    def test_normal(self):
        r = parse_row(["2026-08-14", "1355.000", "1341.990", "1359.000", "1338.140", "29853.000"])
        assert r is not None
        assert r["trade_date"] == "2026-08-14"
        assert r["open"] == 1355.0
        assert r["close"] == 1341.99
        assert r["high"] == 1359.0
        assert r["low"] == 1338.14
        assert r["vol"] == 29853.0
        assert r["amount"] is None

    def test_short_row(self):
        assert parse_row(["2026-08-14", "1355.0"]) is None

    def test_bad_date(self):
        assert parse_row(["2026/08/14", "1", "2", "3", "4", "5"]) is None

    def test_bad_numbers(self):
        r = parse_row(["2026-08-14", "abc", "2", "3", "4", "5"])
        assert r["open"] is None
        assert r["close"] == 2.0
