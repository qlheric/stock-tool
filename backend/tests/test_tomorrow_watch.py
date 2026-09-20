"""明日关注（多源组合）测试：生成 + 落库 + 回填 + 统计 + 复盘集成。"""
import datetime as dt

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.watch_pick import WatchPick
from app.services.tomorrow_watch_service import (
    _backfill_watch,
    _record_watch,
    build_tomorrow_watch,
    compute_watch_stats,
)


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        # 范围删：build_tomorrow_watch 会写入真实 ts_code，无法用测试前缀收窄，
        # 故靠 conftest 强制测试库 + test_db_guard 双保险
        db.query(WatchPick).filter(WatchPick.watch_date >= "2026-08-17").delete()
        db.commit()
    finally:
        db.close()


class TestBuild:
    def test_build_history_8_18(self):
        """8-18（历史交易日）生成明日关注：is_ready=True 且含候选。"""


        r = build_tomorrow_watch(limit=10, date="2026-08-18")
        assert r["is_ready"] is True
        assert r["date"] == "2026-08-18"
        assert isinstance(r["items"], list)
        assert isinstance(r["groups"], list)

    def test_build_weekend_no_data(self):
        """周末（8-16）不生成：is_ready=False。"""
        r = build_tomorrow_watch(limit=10, date="2026-08-16")
        assert r["is_ready"] is False


class TestRecord:
    def test_record_and_backfill(self):
        """落库幂等 + 回填不抛错。"""
        date = "2026-08-17"
        items = [
            {
                "ts_code": "999901.SZ", "symbol": "999901", "name": "测试甲",
                "source": "trend_breakout", "score": 80.0, "refine_score": 80.0,
                "close": 10.0, "pct_chg": 3.0, "reasons": ["测试"], "board": "", "horizon": "mid",
            },
            {
                "ts_code": "999902.SZ", "symbol": "999902", "name": "测试乙",
                "source": "momentum_limit", "score": 70.0, "refine_score": 70.0,
                "close": 20.0, "pct_chg": 10.0, "reasons": ["测试"], "board": "", "horizon": "short",
            },
        ]
        _record_watch(items, date)
        _record_watch(items, date)  # 幂等
        db = SessionLocal()
        try:
            cnt = db.execute(
                select(WatchPick).where(WatchPick.watch_date == date)
            ).scalars().all()
            assert len(cnt) == 2
        finally:
            db.close()
        _backfill_watch()  # 不抛错


class TestStats:
    def test_compute_stats(self):
        s = compute_watch_stats(days=60)
        assert s["samples"] >= 0
        assert "by_source" in s


class TestReportIntegration:
    def test_report_watch_uses_multi_source(self):
        """复盘 _collect_watch 应返回多源候选（含动能组字段）。"""
        from app.services.report_service import _collect_watch

        items = _collect_watch(limit=10)
        assert isinstance(items, list)
        for it in items:
            assert "source" in it or "source_label" in it


# 🔴 慢测试标记（2026-09-13 DSH 实测，加法专项）：本文件跑真选股/重活，
# 单文件耗时 >8 分钟（`run_screener` 单次实测 162 秒）。
# 默认 `pytest` 不跑它（见 backend/pyproject.toml 的 addopts = -m "not slow"）；
# 要跑本文件：`pytest tests/test_tomorrow_watch.py -m slow`；要跑全部：`pytest -m ""`。
pytestmark = pytest.mark.slow
