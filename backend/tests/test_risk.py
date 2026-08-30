"""P0 风控服务单元测试（独立内存库，不污染开发库）。

覆盖：权益计算 / 回撤预警阈值 / 持仓集中度阈值 / 交易计划复盘判定 /
资金账本+年度仪表盘 / 权益快照+预警去重 / 计划全生命周期。
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.alert import AlertRecord
from app.models.board import StockBoard
from app.models.kline import KlineDaily
from app.models.risk import CapitalLedger, EquitySnapshot, TradePlan
from app.models.sim import SimPosition
from app.services import risk_service

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)

YEAR = dt.date.today().year


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(risk_service, "SessionLocal", TEST_SESSION)
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


# ---------------- 纯函数 ----------------

class TestComputeEquity:
    def test_basic(self):
        r = risk_service.compute_equity(100000, 20000, 5000, 3000)
        assert r["capital"] == 120000
        assert r["equity"] == 128000
        assert r["ytd_pct"] == round(8000 / 120000 * 100, 2)

    def test_loss(self):
        r = risk_service.compute_equity(100000, 0, -8000, -2000)
        assert r["equity"] == 90000
        assert r["ytd_pct"] == -10.0

    def test_zero_capital_safe(self):
        r = risk_service.compute_equity(0, 0, 5000, 0)
        assert r["ytd_pct"] == 0.0


class TestCalcDrawdown:
    def test_normal_no_warn(self):
        r = risk_service.calc_drawdown([100, 101, 102])
        assert r["peak"] == 102
        assert r["drawdown_pct"] == 0.0
        assert not r["daily_warn"] and not r["drawdown_warn"]

    def test_daily_loss_warn(self):
        """单日 -3% → 触发单日亏损预警，回撤未超阈值。"""
        r = risk_service.calc_drawdown([100, 97])
        assert r["daily_warn"] is True
        assert r["drawdown_warn"] is False

    def test_daily_loss_boundary_no_warn(self):
        """单日恰好 -2% → 不触发（阈值是严格大于）。"""
        r = risk_service.calc_drawdown([100, 98])
        assert r["daily_warn"] is False

    def test_drawdown_warn(self):
        """从峰值 100 回撤到 91 → 触发累计回撤预警。"""
        r = risk_service.calc_drawdown([100, 100, 95, 91])
        assert r["drawdown_warn"] is True
        assert r["peak"] == 100
        assert r["drawdown_pct"] == -9.0

    def test_empty_safe(self):
        r = risk_service.calc_drawdown([])
        assert r["daily_pnl_pct"] == 0.0
        assert not r["daily_warn"] and not r["drawdown_warn"]


class TestConcentration:
    def test_stock_and_industry_warn(self):
        r = risk_service.calc_concentration([
            {"symbol": "000001", "name": "甲", "industry": "银行", "mv": 20000},
            {"symbol": "000002", "name": "乙", "industry": "白酒", "mv": 30000},
            {"symbol": "000003", "name": "丙", "industry": "白酒", "mv": 50000},
        ])
        assert [w["symbol"] for w in r["stock_warnings"]] == ["000003"]  # 50% > 30
        assert [w["industry"] for w in r["industry_warnings"]] == ["白酒"]  # 80% > 50
        assert r["max_stock"]["symbol"] == "000003"
        assert r["max_industry"]["industry"] == "白酒"

    def test_boundary_no_warn(self):
        """单票恰 30%、单行业恰 50% → 不触发（阈值是严格大于）。"""
        r = risk_service.calc_concentration([
            {"symbol": "A", "name": "a", "industry": "银行", "mv": 25000},
            {"symbol": "B", "name": "b", "industry": "银行", "mv": 25000},
            {"symbol": "C", "name": "c", "industry": "白酒", "mv": 25000},
            {"symbol": "D", "name": "d", "industry": "白酒", "mv": 25000},
        ])
        assert r["stock_warnings"] == []
        assert r["industry_warnings"] == []

    def test_empty_safe(self):
        r = risk_service.calc_concentration([])
        assert r["total_mv"] == 0.0
        assert r["stock_warnings"] == [] and r["industry_warnings"] == []


class TestPlanVerdict:
    def test_stop_discipline(self):
        v = risk_service.plan_verdict(10, 10, 9, 12, 9, "止损")
        assert v["stop_hit"] is True and v["target_hit"] is False
        assert v["pnl_pct"] == -10.0
        assert v["discipline"] == "守纪律"

    def test_target_hit(self):
        v = risk_service.plan_verdict(10, 10, 9, 12, 12.5, "止盈")
        assert v["target_hit"] is True and v["stop_hit"] is False
        assert v["pnl_pct"] == 25.0

    def test_loss_without_stop(self):
        """跌破止损位却未止损 → 纪律警示。"""
        v = risk_service.plan_verdict(10, 10, 9, 12, 9.5, "犹豫")
        assert v["stop_hit"] is False
        assert v["pnl_pct"] == -5.0
        assert "未止损" in v["discipline"]

    def test_exec_deviation(self):
        v = risk_service.plan_verdict(10, 10.5, 9, 12, None, "")
        assert v["exec_ok"] is False
        assert v["discipline"] == "偏离计划"


class TestPlanOdds:
    """盈亏比/期望值测算（下注前看赔率）。"""

    def test_rr2_high_odds(self):
        r = risk_service.plan_odds(10, 8, 14)
        assert r["risk_reward"] == 2.0
        assert r["expectancy"] == pytest.approx(0.45 * 2 - 0.55)
        assert r["verdict"] == "赔率高可做"

    def test_rr1_negative_expectancy(self):
        r = risk_service.plan_odds(10, 9, 11)
        assert r["risk_reward"] == 1.0
        assert r["expectancy"] == pytest.approx(0.45 * 1 - 0.55)
        assert r["verdict"] == "赔率不足建议不做"

    def test_rr15_general(self):
        r = risk_service.plan_odds(10, 9, 11.5)
        assert r["risk_reward"] == 1.5
        assert r["verdict"] == "赔率一般"

    def test_stop_above_entry_no_odds(self):
        r = risk_service.plan_odds(10, 10.5, 14)
        assert r["risk_reward"] is None
        assert r["expectancy"] is None
        assert r["verdict"] == "赔率不足建议不做"

    def test_all_none(self):
        r = risk_service.plan_odds(None, None, None)
        assert r["risk_reward"] is None
        assert r["expectancy"] is None
        assert r["verdict"] == "未设置止损/目标价"

    def test_higher_win_rate_higher_expectancy(self):
        base = risk_service.plan_odds(10, 8, 14, win_rate=0.45)
        high = risk_service.plan_odds(10, 8, 14, win_rate=0.9)
        assert high["expectancy"] > base["expectancy"]

    def test_win_rate_clamped(self):
        r = risk_service.plan_odds(10, 9, 11, win_rate=0)
        assert r["win_rate"] == 0.01

    def test_plan_to_dict_has_odds(self):
        p = risk_service.create_plan(
            ts_code="600519.SH", symbol="600519", name="甲", plan_date=f"{YEAR}-01-10",
            buy_logic="回踩20日线企稳", entry_price=10, stop_price=8,
            target_price=14, position_pct=20,
        )
        assert "odds" in p
        assert p["odds"]["risk_reward"] == 2.0
        assert p["odds"]["verdict"] == "赔率高可做"

    def test_review_verdict_has_odds(self):
        p = risk_service.create_plan(
            ts_code="600519.SH", symbol="600519", name="甲", plan_date=f"{YEAR}-01-10",
            buy_logic="回踩20日线企稳", entry_price=10, stop_price=8,
            target_price=14, position_pct=20,
        )
        risk_service.mark_executed(p["id"], f"{YEAR}-01-12", 10)
        risk_service.mark_closed(p["id"], f"{YEAR}-02-01", 14, "止盈")
        review = risk_service.get_plan_review(p["id"])
        assert "odds" in review["verdict"]
        assert review["verdict"]["odds"]["risk_reward"] == 2.0


class TestIntradayFreeze:
    def _seed(self, db):
        db.add_all([
            CapitalLedger(entry_date=f"{YEAR - 1}-12-31", entry_type="init", amount=100000),
            SimPosition(ts_code="600519.SH", symbol="600519", name="甲", strategy="manual",
                        buy_date=f"{YEAR}-01-10", buy_price=100, qty=1000, status="open"),
        ])
        db.commit()

    def _mock_spot(self, monkeypatch, price):
        from app.collectors import spot_adapter
        monkeypatch.setattr(
            spot_adapter, "fetch_spot",
            lambda require_fund=False: [{"symbol": "600519", "price": price, "is_stale": False}],
        )

    def test_freeze_trigger_and_dedup(self, monkeypatch):
        with TEST_SESSION() as db:
            self._seed(db)
            # 前一日基准快照 100000
            db.add(EquitySnapshot(trade_date="2025-01-09", equity=100000, base_capital=100000,
                                  peak_equity=100000, drawdown_pct=0, daily_pnl_pct=0))
            db.commit()
        self._mock_spot(monkeypatch, 97.0)  # 浮亏 -3000 → 权益 97000 → 当日 -3%
        r = risk_service.snapshot_equity(intraday=True)
        assert r["intraday"] is True
        assert r["frozen"] is True
        assert r["daily_pnl_pct"] == -3.0
        assert r["warnings"] == ["intraday_freeze"]
        # 触发后状态接口
        st = risk_service.get_intraday_status()
        assert st["frozen"] is True
        assert st["day_pct"] == -3.0
        # 已冻结后再调用：不重复推送
        r2 = risk_service.snapshot_equity(intraday=True)
        assert r2["frozen"] is True
        assert r2["warnings"] == []
        with TEST_SESSION() as db:
            alerts = db.query(AlertRecord).filter(AlertRecord.ts_code == "PORTFOLIO").all()
        assert len(alerts) == 1
        assert "日内熔断" in alerts[0].content

    def test_no_freeze_above_threshold(self, monkeypatch):
        with TEST_SESSION() as db:
            self._seed(db)
            db.add(EquitySnapshot(trade_date="2025-01-09", equity=100000, base_capital=100000,
                                  peak_equity=100000, drawdown_pct=0, daily_pnl_pct=0))
            db.commit()
        self._mock_spot(monkeypatch, 99.0)  # 当日 -1% → 不熔断
        r = risk_service.snapshot_equity(intraday=True)
        assert r["frozen"] is False
        assert r["warnings"] == []

    def test_status_without_data(self):
        st = risk_service.get_intraday_status()
        assert st["frozen"] is False
        assert st["base_equity"] is None


# ---------------- 资金账本 + 年度仪表盘 ----------------

def _seed_capital_and_trades(db):
    """年初资金 11 万（10万init + 上年入金1万），年内 +2万/-5千，已实现 -1000。"""
    db.add_all([
        CapitalLedger(entry_date=f"{YEAR - 1}-12-31", entry_type="init", amount=100000),
        CapitalLedger(entry_date=f"{YEAR - 1}-06-01", entry_type="deposit", amount=10000),
        CapitalLedger(entry_date=f"{YEAR}-03-01", entry_type="deposit", amount=20000),
        CapitalLedger(entry_date=f"{YEAR}-06-01", entry_type="withdraw", amount=5000),
    ])
    db.add_all([
        SimPosition(ts_code="600519.SH", symbol="600519", name="甲", strategy="manual",
                    buy_date=f"{YEAR}-01-10", buy_price=100, qty=100, status="closed",
                    sell_date=f"{YEAR}-02-10", sell_price=110, pnl_pct=10),
        SimPosition(ts_code="000001.SZ", symbol="000001", name="乙", strategy="manual",
                    buy_date=f"{YEAR}-04-10", buy_price=200, qty=100, status="closed",
                    sell_date=f"{YEAR}-05-15", sell_price=180, pnl_pct=-10),
    ])
    db.commit()


class TestCapitalAndDashboard:
    def _seed(self, db):
        _seed_capital_and_trades(db)

    def test_capital_rules(self):
        with TEST_SESSION() as db:
            self._seed(db)
            base, flows = risk_service._capital(db, YEAR)
            assert base == 110000
            assert flows == 15000

    def test_dashboard(self):
        with TEST_SESSION() as db:
            self._seed(db)
        d = risk_service.get_dashboard()
        assert d["year"] == YEAR
        assert d["base_capital"] == 110000
        assert d["flows_ytd"] == 15000
        assert d["realized_ytd"] == -1000  # 100*(110-100) + 100*(180-200)
        assert d["float_pnl"] == 0
        assert d["equity"] == 124000
        assert d["ytd_pct"] == -0.8
        # 目标进度：距 80/60/50 目标的缺口
        assert d["goals"][0]["target"] == 80
        assert not d["goals"][0]["reached"]
        assert d["goals"][0]["gap"] == 80.8
        # 月度分组：2月 +1000，5月 -2000
        months = {m["period"]: m["pnl"] for m in d["monthly"]}
        assert months == {f"{YEAR}-02": 1000.0, f"{YEAR}-05": -2000.0}
        assert len(d["weekly"]) == 2
        assert d["open_count"] == 0
        assert d["days_total"] == 365 or d["days_total"] == 366

    def test_add_capital_validation(self):
        r = risk_service.add_capital(f"{YEAR}-01-01", "bad_type", 1000)
        assert "error" in r
        r = risk_service.add_capital(f"{YEAR}-01-01", "init", -5)
        assert "error" in r

    def test_list_capital_sorted(self):
        risk_service.add_capital(f"{YEAR}-02-01", "deposit", 1000, "补仓")
        risk_service.add_capital(f"{YEAR}-01-01", "init", 100000, "年初")
        rows = risk_service.list_capital()
        assert [r["entry_date"] for r in rows] == [f"{YEAR}-01-01", f"{YEAR}-02-01"]


# ---------------- 权益快照 + 回撤预警 ----------------

def _seed_positions(db, close):
    db.add_all([
        CapitalLedger(entry_date=f"{YEAR - 1}-12-31", entry_type="init", amount=100000),
        SimPosition(ts_code="600519.SH", symbol="600519", name="甲", strategy="manual",
                    buy_date=f"{YEAR}-01-10", buy_price=100, qty=1000, status="open",
                    stop_price=90),
        KlineDaily(ts_code="600519.SH", trade_date="2025-01-10", close=close),
    ])
    db.commit()


class TestSnapshotDrawdown:
    def _update_close(self, db, close):
        db.query(KlineDaily).update({KlineDaily.close: close})
        db.commit()

    def test_snapshot_and_alerts(self):
        with TEST_SESSION() as db:
            _seed_positions(db, 100.0)
        r1 = risk_service.snapshot_equity()  # 首日快照：无前一日基准，单日 0
        assert r1["equity"] == 100000
        assert r1["daily_pnl_pct"] == 0.0
        assert r1["warnings"] == []

        # 前一日基准快照（权益 100000，峰值 100000）
        with TEST_SESSION() as db:
            db.add(EquitySnapshot(trade_date="2025-01-09", equity=100000, base_capital=100000,
                                  peak_equity=100000, drawdown_pct=0, daily_pnl_pct=0))
            db.commit()

        with TEST_SESSION() as db:
            self._update_close(db, 97.0)
        r2 = risk_service.snapshot_equity()  # equity 97000 → 单日 -3%
        assert r2["daily_pnl_pct"] == -3.0
        assert r2["warnings"] == ["daily"]

        with TEST_SESSION() as db:
            self._update_close(db, 91.0)
        r3 = risk_service.snapshot_equity()  # equity 91000 → 单日 -9% 且回撤 -9%
        assert r3["daily_pnl_pct"] == -9.0
        assert r3["drawdown_pct"] == -9.0
        assert r3["warnings"] == ["daily", "drawdown"]

        # 同日重复快照不重复发预警
        risk_service.snapshot_equity()
        with TEST_SESSION() as db:
            alerts = db.query(AlertRecord).filter(AlertRecord.ts_code == "PORTFOLIO").all()
        assert len(alerts) == 2
        assert any("单日亏损" in a.content for a in alerts)
        assert any("累计回撤" in a.content for a in alerts)

    def test_drawdown_panel(self):
        with TEST_SESSION() as db:
            _seed_positions(db, 100.0)
            db.add(EquitySnapshot(trade_date="2025-01-09", equity=100000, base_capital=100000,
                                  peak_equity=100000, drawdown_pct=0, daily_pnl_pct=0))
            db.commit()
        risk_service.snapshot_equity()
        d = risk_service.get_drawdown()
        assert len(d["series"]) >= 2
        assert d["latest"]["equity"] == 100000
        assert d["status"]["daily_warn"] is False
        assert d["thresholds"]["daily_loss"] == 2.0
        assert d["thresholds"]["drawdown"] == 8.0


# ---------------- 持仓集中度（DB） ----------------

class TestConcentrationDb:
    def test_positions_and_warnings(self):
        with TEST_SESSION() as db:
            db.add_all([
                SimPosition(ts_code="600519.SH", symbol="600519", name="甲", strategy="manual",
                            buy_date=f"{YEAR}-01-10", buy_price=100, qty=100, status="open"),
                SimPosition(ts_code="000001.SZ", symbol="000001", name="乙", strategy="manual",
                            buy_date=f"{YEAR}-01-10", buy_price=100, qty=400, status="open"),
                KlineDaily(ts_code="600519.SH", trade_date="2025-01-10", close=100),
                KlineDaily(ts_code="000001.SZ", trade_date="2025-01-10", close=100),
                StockBoard(symbol="600519", name="甲", board="白酒"),
                StockBoard(symbol="000001", name="乙", board="银行"),
            ])
            db.commit()
        r = risk_service.get_concentration()
        assert len(r["positions"]) == 2
        assert r["total_mv"] == 50000
        assert [w["symbol"] for w in r["stock_warnings"]] == ["000001"]  # 80%
        assert [w["industry"] for w in r["industry_warnings"]] == ["银行"]
        assert r["positions"][0]["industry"] == "白酒"


# ---------------- 交易计划全生命周期 ----------------

class TestTradePlanLifecycle:
    def _create(self):
        return risk_service.create_plan(
            ts_code="600519.SH", symbol="600519", name="甲", plan_date=f"{YEAR}-01-10",
            buy_logic="回踩20日线企稳", entry_price=100, stop_price=92,
            target_price=120, position_pct=20,
        )

    def test_full_lifecycle(self):
        p = self._create()
        assert p["status"] == "planned"
        assert p["position_pct"] == 20

        rows = risk_service.list_plans()
        assert len(rows) == 1

        p = risk_service.mark_executed(p["id"], f"{YEAR}-01-12", 100.5)
        assert p["status"] == "executed" and p["exec_price"] == 100.5

        p = risk_service.mark_closed(p["id"], f"{YEAR}-02-01", 92, "止损")
        assert p["status"] == "closed"
        assert p["result_pnl_pct"] == round((92 - 100.5) / 100.5 * 100, 2)

        review = risk_service.get_plan_review(p["id"])
        assert review["verdict"]["stop_hit"] is True
        assert review["verdict"]["discipline"] == "守纪律"

        assert risk_service.delete_plan(p["id"]) is True
        assert risk_service.list_plans() == []

    def test_abandon(self):
        p = self._create()
        risk_service.mark_abandoned(p["id"], "大盘破位，放弃")
        rows = risk_service.list_plans(status="abandoned")
        assert len(rows) == 1 and rows[0]["review"] == "大盘破位，放弃"

    def test_update_and_missing(self):
        p = self._create()
        updated = risk_service.update_plan(p["id"], review="复盘：执行到位")
        assert updated["review"] == "复盘：执行到位"
        assert risk_service.update_plan(99999, review="x") is None
        assert risk_service.get_plan_review(99999) is None
        assert risk_service.delete_plan(99999) is False

    def test_resolve_stock(self):
        from app.models.stock import StockBasic

        with TEST_SESSION() as db:
            db.add(StockBasic(ts_code="600519.SH", symbol="600519", name="贵州茅台"))
            db.commit()
        r = risk_service.resolve_stock("600519")
        assert r == {"ts_code": "600519.SH", "symbol": "600519", "name": "贵州茅台"}
        assert risk_service.resolve_stock("999999") is None
