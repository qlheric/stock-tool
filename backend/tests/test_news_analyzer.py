"""快讯新闻分析器单元测试：板块识别 / 利好利空方向 / 无用过滤 / 重要判定。"""
from app.services.news_analyzer import analyze_flash


class TestSectorRecognition:
    def test_semiconductor(self):
        r = analyze_flash("半导体设备龙头中标大单，国产替代提速", "中标光刻设备订单，业绩预增")
        assert "半导体" in r["sectors"]
        assert r["direction"] == "利好"

    def test_bank(self):
        r = analyze_flash("央行宣布降准0.5个百分点", "释放长期资金约1万亿元")
        assert "银行金融" in r["sectors"]

    def test_multi_sector_capped(self):
        # 同时命中多个板块，最多标注 3 个
        r = analyze_flash("AI算力+芯片+光模块爆发", "数据中心需求旺盛")
        assert len(r["sectors"]) <= 3
        assert r["sectors"]

    def test_no_sector(self):
        r = analyze_flash("今日天气晴转多云", "华北地区气温回升")
        assert r["sectors"] == []


class TestDirection:
    def test_positive(self):
        r = analyze_flash("某公司中标大单，业绩预增，股价涨停", "")
        assert r["direction"] == "利好"
        assert r["score"] > 30

    def test_negative(self):
        r = analyze_flash("某公司违规被立案调查，涉嫌财务造假", "")
        assert r["direction"] == "利空"
        assert r["score"] < -30

    def test_neutral(self):
        r = analyze_flash("公司召开年度股东大会", "")
        assert r["direction"] in ("中性", "利好", "利空")

    def test_mixed_net(self):
        # 利好+利空词对冲
        r = analyze_flash("业绩预增但遭大股东减持", "")
        assert r["score"] < 30  # 减持对冲后分数不高


class TestUselessFilter:
    def test_useless_no_sector_neutral(self):
        r = analyze_flash("今日天气晴转多云", "华北气温回升")
        assert r["useless"] is True

    def test_kept_when_sector(self):
        r = analyze_flash("锂电池价格上调，龙头受益", "动力电池涨价")
        assert r["useless"] is False

    def test_kept_when_strong_sentiment(self):
        # 无板块但强利好（宏观政策）→ 保留
        r = analyze_flash("重磅！证监会发布重大利好政策", "")
        assert r["useless"] is False

    def test_important_flag(self):
        r = analyze_flash("半导体龙头中标大单，业绩预增30%", "")
        assert r["important"] is True
        assert "重要" in r["reason"]


class TestReasonOutput:
    def test_reason_structure(self):
        r = analyze_flash("黄金价格创新高", "国际金价突破历史新高")
        assert "板块：" in r["reason"]
        assert "利好" in r["reason"] or "利空" in r["reason"]
