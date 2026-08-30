"""腾讯 qt 实时行情适配器测试（2s 滚动核心解析逻辑）。"""
from app.collectors.tencent_quote_adapter import normalize_code, parse_qt_line


def make_line(code6: str, name: str, close: str, pre_close: str, time: str, change: str, pct: str) -> str:
    """构造 ≥33 字段的 qt 行（字段 5-29 填充占位）。"""
    parts = [""] * 33
    parts[1] = name
    parts[2] = code6
    parts[3] = close
    parts[4] = pre_close
    parts[30] = time
    parts[31] = change
    parts[32] = pct
    return "~".join(parts)


class TestParseQtLine:
    def test_index(self):
        # 上证指数样例（2026-08-15 盘中）
        line = make_line("000001", "上证指数", "3378.456", "3361.123", "20260815103001", "17.333", "0.52")
        r = parse_qt_line("sh000001", line)
        assert r is not None
        assert r["key"] == "sh000001"
        assert r["symbol"] == "000001"
        assert r["name"] == "上证指数"
        assert r["close"] == 3378.456
        assert r["pre_close"] == 3361.123
        assert r["change"] == 17.333
        assert r["pct_chg"] == 0.52
        assert r["time"] == "20260815103001"

    def test_stock(self):
        # 平安银行（与 sh000001 同 6 位代码，靠 key 区分）
        line = make_line("000001", "平安银行", "10.12", "10.05", "20260815103000", "0.07", "0.70")
        r = parse_qt_line("sz000001", line)
        assert r is not None
        assert r["key"] == "sz000001"
        assert r["symbol"] == "000001"
        assert r["close"] == 10.12

    def test_bad_number(self):
        # 停牌/无行情：价格为 "-" 时 close 为 None，不崩溃
        line = make_line("600667", "太极实业", "-", "9.80", "", "-", "-")
        r = parse_qt_line("sh600667", line)
        assert r is not None
        assert r["close"] is None
        assert r["pct_chg"] is None

    def test_short_line(self):
        assert parse_qt_line("sh000001", "a~b~c") is None

    def test_bad_code(self):
        line = make_line("abc", "上证指数", "1", "1", "", "1", "1")
        assert parse_qt_line("sh000001", line) is None


class TestNormalizeCode:
    def test_stock_6x(self):
        assert normalize_code("600519") == "sh600519"
        assert normalize_code("601318") == "sh601318"

    def test_stock_0x(self):
        # 平安银行 → 深市（与 sh000001 指数区分）
        assert normalize_code("000001") == "sz000001"

    def test_stock_3x(self):
        assert normalize_code("300750") == "sz300750"

    def test_prefixed(self):
        assert normalize_code("sh600519") == "sh600519"
        assert normalize_code("BJ430047") == "bj430047"

    def test_indexes(self):
        assert normalize_code("000300") == "sz000300"
        assert normalize_code("000905") == "sz000905"
