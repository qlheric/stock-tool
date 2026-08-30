"""新浪实时行情适配器测试（解析逻辑）。"""
from app.collectors.sina_realtime_adapter import parse_gb, parse_hk

# 实测样例（2026-08-15）
GB_LINE = ('道琼斯,53732.4102,-0.20,2026-08-15 04:41:25,-107.5800,53842.8008,53890.8398,'
           '53673.4688,54744.3281,44579.0312,319617349,483319812,0,0.00,--')
HK_LINE = ('HSI,恒生指数,25219.150,25396.510,25311.860,25089.140,25116.850,-279.660,-1.101,'
           '0.00000,0.00000,254179239,11139699946,0.000,0.000,28056.100,22518.000,2026/08/14,16:08')


class TestParseGb:
    def test_normal(self):
        r = parse_gb(GB_LINE)
        assert r["name"] == "道琼斯"
        assert r["close"] == 53732.4102
        assert r["pct_chg"] == -0.20
        assert r["change"] == -107.58
        assert r["time"] == "2026-08-15 04:41:25"

    def test_short(self):
        assert parse_gb("a,b") is None


class TestParseHk:
    def test_normal(self):
        r = parse_hk(HK_LINE)
        assert r["name"] == "恒生指数"
        assert r["close"] == 25116.85
        assert r["change"] == -279.66
        assert r["pct_chg"] == -1.101
        assert "2026/08/14" in r["time"]

    def test_short(self):
        assert parse_hk("a,b,c") is None
