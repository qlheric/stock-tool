"""席位匹配服务单元测试（纯函数，不连库）。

覆盖：单席位命中 / 溢价字段 / 前缀子串匹配 / 未知席位 / 批量分组 / 行级增强 / 数据表健康检查。
"""
from app.data.seat_map import MATCH_WARN_2026, SEATS
from app.services import seat_matcher as sm


class TestMatchSeat:
    def test_zhangmengzhu(self):
        """章盟主上海江苏路席位命中。"""
        hits = sm.match_seat("国泰君安证券股份有限公司上海江苏路证券营业部")
        assert "章盟主" in [h["nick"] for h in hits]

    def test_chenxiaoqun_premium(self):
        """陈小群大连黄河路席位命中，且溢价为 next_day_57。"""
        hits = sm.match_seat("中国银河证券股份有限公司大连黄河路证券营业部")
        nicks = [h["nick"] for h in hits]
        assert "陈小群" in nicks
        chen = next(h for h in hits if h["nick"] == "陈小群")
        assert chen["premium"] == "next_day_57"

    def test_lasa_premium_negative(self):
        """拉萨天团按前缀子串命中，溢价为 negative（反向指标）。"""
        hits = sm.match_seat("东方财富证券股份有限公司拉萨团结路第二证券营业部")
        nicks = [h["nick"] for h in hits]
        assert "拉萨天团" in nicks
        lasa = next(h for h in hits if h["nick"] == "拉萨天团")
        assert lasa["premium"] == "negative"

    def test_sunanbang_substring(self):
        """苏南帮无锡系列席位命中（关键词"华泰证券股份有限公司无锡"子串包含）。"""
        hits = sm.match_seat("华泰证券股份有限公司无锡解放西路证券营业部")
        assert "苏南帮" in [h["nick"] for h in hits]

    def test_unknown_empty(self):
        """未知席位返回空列表。"""
        assert sm.match_seat("某某证券营业部") == []


class TestMatchSeats:
    def test_group_three_names(self):
        """3 个名字各命中一个不同游资，分组正确。"""
        names = [
            "国泰君安证券股份有限公司上海江苏路证券营业部",  # 章盟主
            "中国银河证券股份有限公司大连黄河路证券营业部",  # 陈小群
            "东方财富证券股份有限公司拉萨团结路第二证券营业部",  # 拉萨天团
        ]
        grouped = sm.match_seats(names)
        assert set(grouped.keys()) == {"章盟主", "陈小群", "拉萨天团"}
        assert grouped["章盟主"] == [
            {"nick": "章盟主", "seat_name": "国泰君安证券股份有限公司上海江苏路证券营业部"}
        ]
        assert grouped["陈小群"][0]["seat_name"] == "中国银河证券股份有限公司大连黄河路证券营业部"
        assert grouped["拉萨天团"][0]["nick"] == "拉萨天团"


class TestEnrichSeats:
    def test_enrich_two_rows(self):
        """两行输入：命中行带 youzi 字段，未命中行为空列表。"""
        rows = [
            {"seat_name": "国泰君安证券股份有限公司上海江苏路证券营业部", "trade_date": "2026-08-10"},
            {"seat_name": "某某证券营业部", "trade_date": "2026-08-10"},
        ]
        out = sm.enrich_seats(rows)
        assert len(out) == 2
        # 命中行：youzi 及衍生字段齐全
        assert "youzi" in out[0]
        assert out[0]["youzi"] == ["章盟主"]
        assert out[0]["youzi_style"] == ["大资金趋势波段，格局锁仓"]
        assert out[0]["youzi_premium"] == ["neutral"]
        # 未命中行：三个字段均为空列表，且原始字段保留
        assert out[1]["youzi"] == []
        assert out[1]["youzi_style"] == []
        assert out[1]["youzi_premium"] == []
        assert out[1]["trade_date"] == "2026-08-10"


class TestSeatMapSanity:
    def test_no_excluded_keys(self):
        """SEATS 中不含关键词过宽、会误伤的"瑞鹤仙"与"鑫多多"。"""
        assert "瑞鹤仙" not in SEATS
        assert "鑫多多" not in SEATS

    def test_beijing_chaoshou_empty_seats(self):
        """北京炒家无固定席位，seats 以空字符串占位。"""
        assert SEATS["北京炒家"]["seats"] == [""]
        # 空关键词不得参与匹配
        assert sm.match_seat("国泰君安证券股份有限公司上海江苏路证券营业部")

    def test_match_warn_constant(self):
        """免责提示常量存在且非空。"""
        assert isinstance(MATCH_WARN_2026, str)
        assert MATCH_WARN_2026
