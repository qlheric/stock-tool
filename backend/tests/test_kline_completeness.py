"""kline_completeness 基准口径排除北交所（.BJ）的回归测试。

用未来合成交易日 + 专属 ts_code 前缀（KBJT），避免与测试库真实数据冲突；
清理时按前缀删除，不碰真实数据（沿用 test_evolution 的隔离思路）。
"""
import pytest

from app.core.database import SessionLocal
from app.models.kline import KlineDaily
from app.services.fetch_service import kline_completeness

# 专属合成代码前缀（真实库不会用到）；后缀 .SH/.BJ 区分市场
PREFIX = "KBJT"
TODAY = "2099-01-02"
PREV = "2099-01-01"


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(KlineDaily).filter(KlineDaily.ts_code.like(f"{PREFIX}%")).delete()
        db.commit()
    finally:
        db.close()


def _seed(db):
    # 前一交易日：沪深 20 只 + 北交所 5 只
    for i in range(20):
        db.add(KlineDaily(ts_code=f"{PREFIX}{i:04d}.SH", trade_date=PREV, close=10))
    for i in range(5):
        db.add(KlineDaily(ts_code=f"{PREFIX}{i:04d}.BJ", trade_date=PREV, close=10))
    # 今日：沪深 15 只 + 北交所 5 只
    for i in range(15):
        db.add(KlineDaily(ts_code=f"{PREFIX}{i:04d}.SH", trade_date=TODAY, close=10))
    for i in range(5):
        db.add(KlineDaily(ts_code=f"{PREFIX}{i:04d}.BJ", trade_date=TODAY, close=10))
    db.commit()


def test_kline_completeness_excludes_bj():
    """今日条数（count）与基准（base）统计均排除 .BJ：只数沪深，不含北交所。"""
    db = SessionLocal()
    try:
        _seed(db)
        result = kline_completeness(TODAY)
    finally:
        db.close()
    assert result["base"] == 20   # 前一交易日排除 5 只北交所
    assert result["count"] == 15  # 今日排除 5 只北交所
