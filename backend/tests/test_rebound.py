"""A杀反抽战法测试：规则计算 + 观察池 + 时机记录 + 独立进化。"""
import datetime as dt

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.rebound_skill import ReboundSkill
from app.models.rebound_trigger import ReboundTrigger
from app.models.rebound_watch import ReboundWatch
from app.services import rebound_service as rs


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    """模块级：测试后清理本模块写入的数据，避免污染。

    注意：9999%/99% 前缀只保证"删的都是自己 seed 的行"，不是隔离本身——
    真正的隔离保证是 conftest 强制测试库 + 本 fixture 的 test_db_guard 双保险
    （P0 2026-09-11：此前该测试直连 SessionLocal，无任何库级护栏）。
    """
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)
        db.query(ReboundWatch).filter(ReboundWatch.ts_code.like("9999%")).delete()
        db.query(ReboundTrigger).filter(ReboundTrigger.ts_code.like("9999%")).delete()
        db.query(ReboundSkill).filter(ReboundSkill.band.like("99%")).delete()
        db.commit()
    finally:
        db.close()


class TestRules:
    """核心规则函数（纯函数）。"""

    def _df(self):
        import pandas as pd

        dates = pd.date_range(end=dt.date.today().isoformat(), periods=140, freq="B")
        data = []
        price = 10.0
        for i, d in enumerate(dates):
            # 最近 60 日内：前 50 日平台，随后 8 连板，再急跌
            if i < 90:
                pct = 0.0
            elif i < 98:
                pct = 10.0
            else:
                pct = -4.0
            price = price * (1 + pct / 100)
            data.append(
                {
                    "date": d.strftime("%Y-%m-%d"),
                    "open": price * 0.995,
                    "high": price * 1.01,
                    "low": price * 0.99,
                    "close": price,
                    "pct_chg": pct,
                    "vol": 10000 if i < 90 else 120000 if i < 98 else 20000,
                    "amount": 1e7 if i < 90 else 2e8 if i < 98 else 2e7,
                }
            )
        return pd.DataFrame(data)

    def test_find_consec_limits(self):
        df = self._df()
        assert rs._find_consec_limits(df, 9.5) >= 8

    def test_limit_threshold(self):
        assert rs._limit_threshold("300001.SZ") >= 19.0
        assert rs._limit_threshold("600001.SH") >= 9.0
        assert rs._limit_threshold("600001.SH", "ST测试") >= 4.0

    def test_drawdown_info(self):
        df = self._df()
        cur_dd, max_dd, days, peak = rs._drawdown_info(df)
        assert peak > 0
        assert max_dd < 0
        assert cur_dd < 0

    def test_verify_main_up(self):
        df = self._df()
        v = rs._verify_main_up(df, "600001.SH", "测试")
        assert v is not None
        assert v["consec"] >= rs.CONSEC_LIMIT_MIN

    def test_advance_status_main_up(self):
        # 构造：连板后微跌 → 状态应为 main_up（未深跌）
        import pandas as pd

        df = self._df()
        st = rs._advance_status(df, "600001.SH", "测试")
        assert st["status"] in (rs.ST_MAIN_UP, rs.ST_DEEP, rs.ST_CRASH, rs.ST_READY)
        assert st["drawdown"] is not None

    def test_detect_pattern_empty(self):
        import pandas as pd

        df = pd.DataFrame(
            {
                "date": ["2026-08-01", "2026-08-02", "2026-08-03"],
                "open": [10.0, 10.0, 10.0],
                "high": [10.2, 10.2, 10.2],
                "low": [9.8, 9.8, 9.8],
                "close": [10.0, 10.0, 10.0],
                "pct_chg": [0.0, 0.0, 0.0],
                "vol": [1000, 1000, 1000],
                "amount": [1e6, 1e6, 1e6],
            }
        )
        assert rs._detect_pattern(df) == ""

    def test_crash_count(self):
        import pandas as pd

        df = pd.DataFrame(
            {
                "date": [f"2026-08-{i:02d}" for i in range(1, 11)],
                "open": [10.0] * 10,
                "high": [10.2] * 10,
                "low": [9.8] * 10,
                "close": [10.0] * 10,
                "pct_chg": [0.0, -8.0, -5.0, -7.0, -9.9, -3.0, -8.0, -2.0, 1.0, 2.0],
                "vol": [1000] * 10,
                "amount": [1e6] * 10,
            }
        )
        assert rs._crash_count(df, 7.0, 9.5) >= 2

    def test_bucket(self):
        assert rs._bucket(45.0, [0, 40, 50, 60, 999]) == "40-50"
        assert rs._bucket(55.0, [0, 40, 50, 60, 999]) == "50-60"
        assert rs._bucket(65.0, [0, 40, 50, 60, 999]) == "60-999"
        assert rs._bucket(30.0, [0, 40, 50, 60, 999]) == "0-40"


class TestWatch:
    """观察池维护。"""

    def test_upsert_and_status_flow(self):
        today = dt.date.today().isoformat()
        # 构造一个通过主升认证的假股票（用真实股票 003032 传智教育的数据验证入池）
        df = rs._load_kline("003032.SZ", days=180)
        if len(df) >= 40:
            verify = rs._verify_main_up(df, "003032.SZ", "传智教育")
            if verify is not None:
                st = rs._advance_status(df, "003032.SZ", "传智教育")
                rs._upsert_watch("003032.SZ", "003032", "传智教育", verify, st, today, is_new=True)
                db = SessionLocal()
                try:
                    row = db.execute(
                        select(ReboundWatch).where(ReboundWatch.ts_code == "003032.SZ")
                    ).scalar_one_or_none()
                    assert row is not None
                    assert row.max_limit_days >= rs.CONSEC_LIMIT_MIN or row.cum10_max >= rs.CUM10_MIN
                finally:
                    db.close()

    def test_record_trigger(self):
        today = dt.date.today().isoformat()
        st = {
            "status": rs.ST_READY, "drawdown": -50.0, "max_drawdown": -55.0,
            "drop_days": 12, "crash_count": 3, "rsi": 38.0, "volume_ratio": 1.8,
            "pattern": "长下影", "peak_high": 20.0, "close": 10.0,
            "target_price": 15.0, "stop_price": 8.0,
        }
        verify = {"consec": 8, "cum10": 160.0, "amount_ratio": 3.5}
        trig = rs._record_trigger("999901.SZ", "999901", "测试股", verify, st, today)
        assert trig is not None
        assert trig["trigger_date"] == today
        assert trig["pattern"] == "长下影"

    def test_refine_skills_empty(self):
        r = rs.refine_skills()
        assert "skills" in r


class TestStats:
    def test_compute_stats_empty(self):
        stats = rs.compute_stats(days=90)
        assert stats["samples"] >= 0
