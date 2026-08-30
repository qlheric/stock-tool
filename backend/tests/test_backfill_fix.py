"""今日修复回归：回填 or_ 条件、_board_of 板块映射、早盘宝错过窗口（宁缺毋滥）。"""
from unittest.mock import patch

from app.core.database import SessionLocal
from sqlalchemy import text


def test_board_of_maps_symbol():
    """_board_of 修复：StockBoard 按 symbol(6位) 匹配，返回真实板块而非"未分类"。"""
    from app.services.master_strategy_service import _board_of

    db = SessionLocal()
    try:
        row = db.execute(text("SELECT symbol, board FROM stock_board LIMIT 1")).fetchone()
        if not row:
            return  # 无板块数据则跳过
        symbol, expected = row
        suffix = ".SH" if symbol.startswith("6") else ".SZ"
        got = _board_of(db, f"{symbol}{suffix}")
        assert got == expected
    finally:
        db.close()


def test_backfills_run_without_error():
    """回填函数（or_ 条件修复后）在真实库上可无错运行（幂等）。"""
    from app.services.evolution_service import backfill_evolution
    from app.services.morning_service import _backfill_morning
    from app.services.tail_service import _backfill_results

    _backfill_morning()
    _backfill_results()
    backfill_evolution()


def test_morning_missed_after_window():
    """错过竞价窗口（9:45 后且无锁定）→ 返回 missed，不现场生成（宁缺毋滥）。"""
    import datetime as dt

    from app.services import morning_service

    fake_today = dt.date(2026, 8, 21)  # 周五，交易日
    fake_now = dt.datetime(2026, 8, 21, 19, 0, 0)

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return fake_today

    class FakeDateTime(dt.datetime):
        @classmethod
        def now(cls):
            return fake_now

    class FakeDT:
        date = FakeDate
        datetime = FakeDateTime
        time = dt.time  # 时间构造直接复用真实类

    with patch("app.services.morning_service.dt", FakeDT):
        r = morning_service.run_morning_screen()

    assert r.get("status") == "missed"
    assert r.get("results") == []
    assert r.get("available_time") == "09:25-09:45"
