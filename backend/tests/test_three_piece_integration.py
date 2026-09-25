"""三件套接入的纯函数级单测（2026-09-11 接入立）。

覆盖（assert 级，不堆框架）：
  1. three_piece_config 锁档参数（分线止损/持有/复合周期归并）
  2. shadow_service._run_filter 方向过滤纯计算（软加权 + 剔除 + 数据不足放行）
  3. shadow_service.record_shadow 影子表写入的最小断言（旧/新两组并列）
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.shadow_pick import ShadowPick
from app.services.direction_filter import DirectionFilterConfig
from app.services.shadow_service import _run_filter, record_shadow
from app.services.three_piece_config import (
    HOLD_DAYS,
    HORIZON_TO_LINE,
    STOP_PCT,
    hold_for_strategy,
    stop_for_strategy,
)


# ───────────────────────── 1. 锁档参数 ─────────────────────────

def test_config_locked_stop_hold():
    """分线止损/持有按 0155 锁档表（short -10%/3、mid -8%/5、long -5%/10）。"""
    assert STOP_PCT == {"short": -0.10, "mid": -0.08, "long": -0.05}
    assert HOLD_DAYS == {"short": 3, "mid": 5, "long": 10}


def test_config_horizon_to_line():
    """复合周期归并：short_mid→mid、mid_long→long（与 TRADING_STYLES 分组一致）。"""
    assert HORIZON_TO_LINE["short"] == "short"
    assert HORIZON_TO_LINE["short_mid"] == "mid"
    assert HORIZON_TO_LINE["mid_long"] == "long"
    assert stop_for_strategy("morning") == -0.10   # morning=短线
    assert stop_for_strategy("tail") == -0.08      # tail=短线/波段→mid
    assert hold_for_strategy("morning") == 3
    assert hold_for_strategy("tail") == 5


# ───────────────────────── 2. 方向过滤纯计算 ─────────────────────────

def test_run_filter_excludes_top_turnover_and_soft_weights():
    items = [
        {"ts_code": "000001.SZ", "symbol": "000001", "name": "低量", "refine_score": 80.0},
        {"ts_code": "000002.SZ", "symbol": "000002", "name": "高量", "refine_score": 80.0},
    ]
    turn_map = {"000001.SZ": 1.0, "000002.SZ": 5.0}   # 高量能分位=1 被剔除
    cfg = DirectionFilterConfig(pct_cap=0.80, soft_weight=0.30, enabled=True)
    kept, excluded = _run_filter(items, "refine_score", turn_map, cfg)

    assert [r["ts_code"] for r in excluded] == ["000002.SZ"]
    low = [r for r in kept if r["ts_code"] == "000001.SZ"][0]
    high = excluded[0]
    # 软加权：低量能票 score_adj 被抬升、高量能票被压（z 符号相反）
    assert low["score_adj"] > low["score"]
    assert high["score_adj"] < high["score"]
    # 原 score / refine_score 不被篡改（可审计）
    assert low["refine_score"] == 80.0 and low["score"] == 80.0
    # 横截面分位：低量能=0、高量能=1
    assert low["dir_pct"] == 0.0 and high["dir_pct"] == 1.0


def test_run_filter_insufficient_data_passes():
    """数据不足的票放行（dir_pct=None、dir_insufficient=True），不误杀。"""
    items = [{"ts_code": "X", "refine_score": 60.0}]
    kept, excluded = _run_filter(items, "refine_score", {}, DirectionFilterConfig())
    assert len(kept) == 1 and not excluded
    assert kept[0]["dir_insufficient"] is True and kept[0]["dir_pct"] is None


# ───────────────────────── 3. 影子表写入 ─────────────────────────

def test_record_shadow_writes_old_new_groups():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    # 只建 shadow_pick 一张表（最小隔离）
    Base.metadata.create_all(bind=engine, tables=[ShadowPick.__table__])
    db = Session()
    try:
        kept = [
            {"ts_code": "000001.SZ", "symbol": "000001", "name": "甲",
             "refine_score": 80.0, "score": 80.0, "score_adj": 81.5, "dir_pct": 0.2},
        ]
        excluded = [
            {"ts_code": "000002.SZ", "symbol": "000002", "name": "乙",
             "refine_score": 79.0, "score": 79.0, "score_adj": 78.0, "dir_pct": 0.9},
        ]
        n = record_shadow(db, "morning", "2026-09-11", kept, excluded, "refine_score", "复苏")
        assert n == 2

        rows = {r.ts_code: r for r in db.query(ShadowPick).all()}
        assert set(rows) == {"000001.SZ", "000002.SZ"}
        assert rows["000001.SZ"].action == "kept" and rows["000001.SZ"].score_new == 81.5
        assert rows["000001.SZ"].score_old == 80.0 and rows["000001.SZ"].regime == "复苏"
        # 被剔除：score_new 记 None（不在"新组"）
        assert rows["000002.SZ"].action == "excluded" and rows["000002.SZ"].score_new is None

        # 幂等：重写不新增
        n2 = record_shadow(db, "morning", "2026-09-11", kept, excluded, "refine_score", "复苏")
        assert n2 == 0 and db.query(ShadowPick).count() == 2
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=[ShadowPick.__table__])
