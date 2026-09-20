"""B12 情绪引擎升级测试：官方四池统计 / 分数微调 / 落库白名单。

覆盖：
- _official_pool_stats 分层晋级率（复用 market_struct_service.tier_promotion）
- 炸板率 zt=80 zb=20 → 20.0、晋级率
- _adjust_score 分数微调（炸板率/晋级率/钳制）
- save_emotion 白名单（含未知键不抛异常）
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.emotion import EmotionDaily
from app.models.zt_pool import DtPool, YztPool, ZbPool, ZtPool
from app.services import emotion_service as es

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    """monkeypatch SessionLocal 到内存库，并建/删所有表。"""
    from app.core import database as db_module
    from app.core.database import Base

    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(es, "SessionLocal", TEST_SESSION)
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


# ---------------- 官方四池统计 ----------------

class TestOfficialPoolStats:
    def test_tier_promotion(self):
        """昨日 2板 4 只 → 今日 3板 2 只（1 只晋级）→ 3板晋级率 25%。"""
        with TEST_SESSION() as db:
            for sym in ["A", "B", "C", "D"]:
                db.add(ZtPool(symbol=sym, trade_date="2026-08-12", limit_days=2))
            db.add(ZtPool(symbol="E", trade_date="2026-08-12", limit_days=1))
            db.add(ZtPool(symbol="A", trade_date="2026-08-13", limit_days=3))
            db.add(ZtPool(symbol="X", trade_date="2026-08-13", limit_days=3))
            db.add(ZtPool(symbol="F", trade_date="2026-08-13", limit_days=1))
            db.commit()

        with TEST_SESSION() as db:
            stats = es._official_pool_stats(db, "2026-08-13")

        assert stats["official_zt"] == 3
        # 复用 tier_promotion：3板 base=昨日2板4只，promoted=1 → 25.0
        assert stats["tier_promotion"][3] == {"promoted": 1, "base": 4, "rate": 25.0}
        assert 1 not in stats["tier_promotion"]  # 首板不算晋级

    def test_break_rate(self):
        """zt=80 zb=20 → 炸板率 20/(80+20)*100 = 20.0。"""
        with TEST_SESSION() as db:
            for i in range(80):
                db.add(ZtPool(symbol=f"Z{i:03d}", trade_date="2026-08-13", limit_days=1))
            for i in range(20):
                db.add(ZbPool(symbol=f"B{i:03d}", trade_date="2026-08-13"))
            db.commit()

        with TEST_SESSION() as db:
            stats = es._official_pool_stats(db, "2026-08-13")

        assert stats["official_zt"] == 80
        assert stats["official_zb"] == 20
        assert stats["break_rate"] == 20.0

    def test_promote_rate(self):
        """YztPool 10 只中 3 只 pct>=9.8 → 晋级率 30.0。"""
        with TEST_SESSION() as db:
            for i in range(10):
                pct = 9.9 if i < 3 else 5.0
                db.add(YztPool(symbol=f"Y{i:02d}", trade_date="2026-08-13", pct=pct))
            db.commit()

        with TEST_SESSION() as db:
            stats = es._official_pool_stats(db, "2026-08-13")

        assert stats["promote_rate"] == 30.0

    def test_empty(self):
        """四表当日均无数据 → 返回空 dict，不抛异常。"""
        with TEST_SESSION() as db:
            assert es._official_pool_stats(db, "2026-08-13") == {}


# ---------------- 分数微调（纯函数） ----------------

class TestAdjustScore:
    def test_break_rate_penalty(self):
        """炸板率 35（30-40 区间）→ 减 5。"""
        assert es._adjust_score(70.0, 35.0, None) == 65.0

    def test_promote_rate_bonus(self):
        """炸板率 35 减 5 得 65，晋级率 55 加 4 → 69。"""
        assert es._adjust_score(70.0, 35.0, 55.0) == 69.0

    def test_clamp_upper(self):
        """晋级率 55 加 4 溢出 → 钳制到 100。"""
        assert es._adjust_score(98.0, None, 55.0) == 100.0

    def test_clamp_lower(self):
        """炸板率 >=40 减 8、晋级率 <=10 减 4 → 钳制到 0。"""
        assert es._adjust_score(3.0, 40.0, 10.0) == 0.0

    def test_no_official(self):
        """无官方数据 → 原样返回。"""
        assert es._adjust_score(70.0, None, None) == 70.0

    def test_low_break_rate_bonus(self):
        """炸板率 <=15 → 加 3。"""
        assert es._adjust_score(70.0, 15.0, None) == 73.0


# ---------------- save_emotion 白名单 ----------------

class TestSaveEmotionWhitelist:
    def test_unknown_keys_ignored(self):
        """result 含官方池新增键 → 不抛异常，未知键不落库，旧键正常存。"""
        result = {
            "trade_date": "2026-08-13",
            "limit_up_count": 10,
            "limit_down_count": 2,
            "true_limit_up": 8,
            "max_height": 3,
            "emotion_score": 65.0,
            "emotion_phase": "回暖",
            "label": "情绪回暖",
            # 官方池增量键（EmotionDaily 无对应列，应被白名单过滤）
            "official_zt_count": 80,
            "official_zb_count": 20,
            "official_dt_count": 5,
            "official_break_rate": 20.0,
            "official_promote_rate": 55.0,
            "official_tier_promotion": {3: {"promoted": 1, "base": 4, "rate": 25.0}},
        }
        es.save_emotion(result)  # 不抛异常

        with TEST_SESSION() as db:
            row = db.query(EmotionDaily).filter(EmotionDaily.trade_date == "2026-08-13").one()
            assert row.limit_up_count == 10
            assert row.emotion_score == 65.0
            assert row.emotion_phase == "回暖"
            # 未知键未落库
            assert not hasattr(row, "official_zt_count")
            assert not hasattr(row, "official_break_rate")

    def test_upsert_whitelist(self):
        """已有记录更新时同样走白名单（未知键不影响 setattr）。"""
        first = {
            "trade_date": "2026-08-13",
            "limit_up_count": 10,
            "emotion_score": 60.0,
            "official_zt_count": 80,
        }
        es.save_emotion(first)

        second = {
            "trade_date": "2026-08-13",
            "limit_up_count": 12,
            "emotion_score": 70.0,
            "official_zt_count": 90,
        }
        es.save_emotion(second)  # 更新路径，不抛异常

        with TEST_SESSION() as db:
            row = db.query(EmotionDaily).filter(EmotionDaily.trade_date == "2026-08-13").one()
            assert row.limit_up_count == 12
            assert row.emotion_score == 70.0

    def test_prev_limit_down_avg_pct_saved(self):
        """任务18 P0-1：新列 prev_limit_down_avg_pct 走白名单落库（hasattr 命中 EmotionDaily 新列）。"""
        result = {
            "trade_date": "2026-08-13",
            "prev_limit_down_avg_pct": -1.5,
        }
        es.save_emotion(result)

        with TEST_SESSION() as db:
            row = db.query(EmotionDaily).filter(EmotionDaily.trade_date == "2026-08-13").one()
            assert row.prev_limit_down_avg_pct == -1.5
