"""P1 市场结构服务单元测试（纯函数 + 内存库）。

覆盖：龙虎榜聚合 / 北向统计 / 概念热度排行 / 连板梯队分组 / 入库幂等 / 梯队查询。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.board import StockBoard
from app.models.kline import KlineDaily
from app.models.market_struct import ConceptDaily, LhbStock
from app.models.stock import StockBasic
from app.services import market_struct_service as ms
from app.services.ingest_market_struct import upsert_concept_daily, upsert_lhb_stocks

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(ms, "SessionLocal", TEST_SESSION)
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


# ---------------- 纯函数 ----------------

class TestAggregateLhb:
    def test_merge_same_stock_day(self):
        rows = [
            {"symbol": "000506", "name": "甲", "trade_date": "2026-08-10", "lhb_net": 100.0,
             "lhb_buy": 200.0, "lhb_sell": 100.0, "reason": "原因A", "close": 10.0},
            {"symbol": "000506", "name": "甲", "trade_date": "2026-08-10", "lhb_net": -50.0,
             "lhb_buy": 300.0, "lhb_sell": 350.0, "reason": "原因B", "close": 10.0},
            {"symbol": "000001", "name": "乙", "trade_date": "2026-08-10", "lhb_net": 30.0,
             "lhb_buy": 30.0, "lhb_sell": 0.0, "reason": "原因C", "close": 5.0},
        ]
        out = ms.aggregate_lhb(rows)
        assert len(out) == 2
        assert out[0]["symbol"] == "000506"
        assert out[0]["lhb_net"] == 50.0
        assert out[0]["lhb_buy"] == 500.0
        assert out[0]["lhb_sell"] == 450.0
        assert out[0]["reasons"] == ["原因A", "原因B"]
        assert out[1]["lhb_net"] == 30.0

    def test_sort_by_net_desc(self):
        rows = [
            {"symbol": "A", "name": "a", "trade_date": "d", "lhb_net": 1.0, "reason": "r"},
            {"symbol": "B", "name": "b", "trade_date": "d", "lhb_net": 9.0, "reason": "r"},
            {"symbol": "C", "name": "c", "trade_date": "d", "lhb_net": -2.0, "reason": "r"},
        ]
        out = ms.aggregate_lhb(rows)
        assert [g["symbol"] for g in out] == ["B", "A", "C"]


class TestNorthStats:
    def test_empty(self):
        s = ms.north_stats([])
        assert s["latest"] is None and s["sum_5d"] is None

    def test_sums(self):
        series = [{"trade_date": f"d{i}", "net_buy": float(i), "cum_net": 100.0, "hold_mv": 500.0}
                  for i in range(1, 8)]
        s = ms.north_stats(series)
        assert s["latest"]["net_buy"] == 7.0
        assert s["sum_5d"] == 3 + 4 + 5 + 6 + 7  # 25
        assert s["sum_20d"] == 28
        assert s["cum_net"] == 100.0


class TestConceptHeat:
    def _mk(self, closes):
        return [{"concept_code": "88", "trade_date": f"d{i}", "close": c} for i, c in enumerate(closes)]

    def test_basic_rank(self):
        by = {"概念甲": self._mk([100, 110, 121]), "概念乙": self._mk([100, 101])}
        heat = ms.concept_heat(by)
        assert heat[0]["concept_name"] == "概念甲"  # 当日 +10% > 乙 +1%
        assert heat[0]["pct_chg"] == 10.0
        assert heat[1]["pct_chg"] == 1.0

    def test_skip_single_row(self):
        by = {"概念甲": self._mk([100])}
        assert ms.concept_heat(by) == []

    def test_fallback_window(self):
        """序列不足 6/21 天时，5/20日基准回退到首日。"""
        by = {"概念甲": self._mk([100, 110])}
        heat = ms.concept_heat(by)
        assert heat[0]["pct_5d"] == 10.0
        assert heat[0]["pct_20d"] == 10.0

    def test_negative_rank(self):
        by = {"概念甲": self._mk([100, 95]), "概念乙": self._mk([100, 102])}
        heat = ms.concept_heat(by)
        assert heat[0]["concept_name"] == "概念乙"
        assert heat[1]["pct_chg"] == -5.0


class TestGroupLadder:
    def test_tiers(self):
        heights = {"600001.SH": 3, "000002.SZ": 3, "300003.SZ": 1, "600004.SH": 1}
        names = {"600001.SH": "甲", "000002.SZ": "乙", "300003.SZ": "丙", "600004.SH": "丁"}
        boards = {"600001": "有色", "000002": "医药", "300003": "软件", "600004": "银行"}
        tiers = ms.group_ladder(heights, names, boards)
        assert [t["height"] for t in tiers] == [3, 1]
        assert tiers[0]["count"] == 2
        assert [s["name"] for s in tiers[0]["stocks"]] == ["乙", "甲"]  # symbol 排序
        assert tiers[0]["stocks"][0]["board"] == "医药"
        assert tiers[1]["count"] == 2

    def test_empty(self):
        assert ms.group_ladder({}, {}, {}) == []


# ---------------- 入库幂等 ----------------

class TestIngest:
    def test_lhb_dedup(self):
        rec = {"symbol": "000506", "name": "甲", "trade_date": "2026-08-10", "reason": "R"}
        with TEST_SESSION() as db:
            assert upsert_lhb_stocks(db, [rec]) == 1
        with TEST_SESSION() as db:
            assert upsert_lhb_stocks(db, [rec]) == 0

    def test_concept_daily_dedup(self):
        rec = {"concept_code": "88", "concept_name": "甲", "trade_date": "2026-08-10", "close": 100.0}
        with TEST_SESSION() as db:
            assert upsert_concept_daily(db, [rec]) == 1
        with TEST_SESSION() as db:
            assert upsert_concept_daily(db, [rec, dict(rec, trade_date="2026-08-11")]) == 1


# ---------------- 连板梯队查询（内存库） ----------------

def _seed_ladder(db):
    """A 三连板、B 断板、C 两连板后未涨停、D 首板；最新交易日 2026-01-06。"""
    stocks = [
        ("600001.SH", "600001", "甲"),
        ("000002.SZ", "000002", "乙"),
        ("300003.SZ", "300003", "丙"),
        ("600004.SH", "600004", "丁"),
    ]
    for ts, sym, name in stocks:
        db.add(StockBasic(ts_code=ts, symbol=sym, name=name))
    klines = [
        # A：3 连板
        ("600001.SH", "2026-01-02", 10.0, 11.0),
        ("600001.SH", "2026-01-05", 11.0, 12.1),
        ("600001.SH", "2026-01-06", 12.1, 13.31),
        # B：1 板后断板
        ("000002.SZ", "2026-01-05", 10.0, 11.0),
        ("000002.SZ", "2026-01-06", 11.0, 11.55),
        # C：2 连板后今日未涨停
        ("300003.SZ", "2026-01-02", 10.0, 11.0),
        ("300003.SZ", "2026-01-05", 11.0, 12.1),
        ("300003.SZ", "2026-01-06", 12.1, 12.22),
        # D：今日首板
        ("600004.SH", "2026-01-06", 10.0, 11.0),
    ]
    for ts, d, pre, close in klines:
        db.add(KlineDaily(ts_code=ts, trade_date=d, pre_close=pre, close=close))
    db.add(StockBoard(symbol="600001", name="甲", board="有色"))
    db.add(StockBoard(symbol="600004", name="丁", board="银行"))
    db.commit()


class TestLhbStats:
    def _rows(self):
        return [
            # (symbol, date) 重复两行（多原因），净买为正，机构解读，1日胜 5日胜
            {"symbol": "A", "trade_date": "d1", "lhb_net": 100, "interpret": "2家机构买入", "ret_1d": 3.0, "ret_5d": 5.0},
            {"symbol": "A", "trade_date": "d1", "lhb_net": 100, "interpret": "2家机构买入", "ret_1d": 3.0, "ret_5d": 5.0},
            # 净买为正，1日负 5日负
            {"symbol": "B", "trade_date": "d1", "lhb_net": 50, "interpret": "游资买入", "ret_1d": -2.0, "ret_5d": -4.0},
            # 净卖，1日负
            {"symbol": "C", "trade_date": "d1", "lhb_net": -80, "interpret": "", "ret_1d": -1.0, "ret_5d": None},
            # 无 ret 数据
            {"symbol": "D", "trade_date": "d1", "lhb_net": 10, "interpret": "", "ret_1d": None, "ret_5d": None},
        ]

    def test_dedup_and_buckets(self):
        stats = ms.lhb_stats(self._rows())
        o = stats["overall"]
        assert o["samples"] == 3  # A/B/C 三只唯一股，D 无 ret 数据
        assert o["win_1d"] == round(1 / 3 * 100, 1)  # 仅 A 正
        assert o["avg_1d"] == 0.0
        assert o["win_5d"] == 50.0  # A 正 B 负，C 无 5 日
        nb = stats["net_buy"]
        assert nb["samples"] == 2  # A、B
        ns = stats["net_sell"]
        assert ns["samples"] == 1  # C
        inst = stats["institution"]
        assert inst["samples"] == 1  # 仅 A 解读含机构

    def test_empty(self):
        stats = ms.lhb_stats([])
        assert stats["overall"] is None
        assert stats["institution"] is None


class TestTierPromotion:
    def test_promotion(self):
        """昨日 2板 4 只 → 今日 3板 2 只（其中 1 只来自昨日2板）→ 3板晋级率 25%。"""
        yday = [
            {"symbol": "A", "limit_days": 2}, {"symbol": "B", "limit_days": 2},
            {"symbol": "C", "limit_days": 2}, {"symbol": "D", "limit_days": 2},
            {"symbol": "E", "limit_days": 1},
        ]
        today = [
            {"symbol": "A", "limit_days": 3}, {"symbol": "X", "limit_days": 3},
            {"symbol": "F", "limit_days": 1},
        ]
        tp = ms.tier_promotion(today, yday)
        assert tp[3] == {"promoted": 1, "base": 4, "rate": 25.0}
        assert 1 not in tp  # 首板不算晋级

    def test_no_base(self):
        """昨日无 N-1 板 → 不输出该层。"""
        assert ms.tier_promotion([{"symbol": "A", "limit_days": 3}], []) == {}

    def test_empty(self):
        assert ms.tier_promotion([], []) == {}


class TestGetLadder:
    def test_ladder(self):
        with TEST_SESSION() as db:
            _seed_ladder(db)
        r = ms.get_ladder()
        assert r["trade_date"] == "2026-01-06"
        assert r["stats"]["limit_up_count"] == 2  # A + D 今日涨停
        assert r["stats"]["max_height"] == 3
        assert r["stats"]["first_board_count"] == 1
        assert [t["height"] for t in r["tiers"]] == [3, 1]
        assert r["tiers"][0]["stocks"][0]["name"] == "甲"
        assert r["tiers"][0]["stocks"][0]["board"] == "有色"
        assert r["tiers"][1]["stocks"][0]["name"] == "丁"

    def test_ladder_no_data(self):
        r = ms.get_ladder()
        assert "error" in r
