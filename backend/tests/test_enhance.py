"""增强功能单元测试：情感分析 / 自选股 / 模拟盘。"""
import pytest

from app.collectors.sentiment import analyze


class TestSentiment:
    def test_positive(self):
        score, label = analyze("公司回购股份 增持 业绩增长", "")
        assert label == "利好"
        assert score > 15

    def test_negative(self):
        score, label = analyze("股东减持 公司预亏 收到处罚", "")
        assert label == "利空"
        assert score < -15

    def test_neutral(self):
        score, label = analyze("公司召开股东大会", "")
        assert label == "中性"
        assert score == 0

    def test_clamped(self):
        """极端文本分数限制在 ±100。"""
        text = "回购 " * 20 + "增持 " * 20 + "中标 " * 20
        score, _ = analyze(text, "")
        assert -100 <= score <= 100

    # ---- 升级版引擎测试 ----

    def test_event_strong_signal(self):
        """事件模式强信号。"""
        score, label = analyze("某公司因财务造假被立案调查", "")
        assert label == "利空"
        assert score <= -60

    def test_negation_inverts(self):
        """否定词反转：'未增长'应为非利好。"""
        pos_score, _ = analyze("公司业绩增长", "")
        neg_score, _ = analyze("公司业绩未增长", "")
        assert neg_score < pos_score

    def test_adverb_scales(self):
        """程度副词：'大幅增长' 比 '增长' 更强。"""
        weak, _ = analyze("公司营收增长", "")
        strong, _ = analyze("公司营收大幅增长", "")
        assert strong > weak

    def test_strong_vs_weak_word(self):
        """强度分级：'立案调查' 比 '风险提示' 更负面。"""
        strong, _ = analyze("公司被立案调查", "")
        weak, _ = analyze("公司发布风险提示", "")
        assert strong < weak


class TestSentimentSignals:
    def test_news_dimension_uses_scores(self):
        """信号引擎资讯维度应反映新闻情感。"""
        from app.signals.dimensions import evaluate_news

        # 不对称：两条利好 + 一条利空 -> 净偏多
        news = [
            {"title": "公司增持回购", "sentiment_score": 50, "sentiment_label": "利好"},
            {"title": "业绩增长超预期", "sentiment_score": 40, "sentiment_label": "利好"},
            {"title": "股东减持", "sentiment_score": -40, "sentiment_label": "利空"},
        ]
        r = evaluate_news({}, news)
        assert r["score"] > 0  # 利好占优
        assert any(s["points"] < 0 for s in r["signals"])  # 含利空信号

    def test_news_dimension_neutral_balanced(self):
        """多空对等时资讯维度为中性。"""
        from app.signals.dimensions import evaluate_news

        news = [
            {"title": "增持", "sentiment_score": 50, "sentiment_label": "利好"},
            {"title": "减持", "sentiment_score": -50, "sentiment_label": "利空"},
        ]
        r = evaluate_news({}, news)
        assert r["score"] == 0.0
