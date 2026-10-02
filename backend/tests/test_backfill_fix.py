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


def test_backfills_run_without_error(monkeypatch):
    """回填幂等，且**绝不用 None 覆盖已回填值**（§18.2 事故：evolution_service 写坏 09-07）。

    判据：三张表 `pct_1d` 非空行数回填前后**不减少**。测试库 kline_daily 与选股代码无交集
    （回填本是 no-op）⇒ 本用例自造受控行（合成代码 990001.SZ + 4 根 bar）让判据真正跑到。
    模拟断网（`forward_return_pct` → None）——判据守卫 `if _v is not None:` 必须拒绝写入；
    删掉守卫 ⇒ 断言红在 `during[name] >= before[name]` 那一行。用毕清理，不留残留。
    """
    from sqlalchemy import delete, func, select

    from app.models.evolution import StrategyEvolution
    from app.models.kline import KlineDaily
    from app.models.morning_pick import MorningPick
    from app.models.tail_pick import TailPick
    from app.services import evolution_service, morning_service, tail_service
    from app.services.evolution_service import backfill_evolution
    from app.services.morning_service import _backfill_morning
    from app.services.tail_service import _backfill_results

    CODE, SYM, D0 = "990001.SZ", "990001", "2026-01-05"  # 合成代码/日期，避开真数据
    DAYS = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]  # 选股日 + 3 根后续 bar（<5 ⇒ pct_5d 留空）

    tables = {
        "morning_pick": MorningPick,
        "tail_pick": TailPick,
        "strategy_evolution": StrategyEvolution,
    }

    def non_null_1d() -> dict:
        db = SessionLocal()
        try:
            return {
                name: db.execute(
                    select(func.count()).select_from(model).where(model.pct_1d.isnot(None))
                ).scalar()
                for name, model in tables.items()
            }
        finally:
            db.close()

    def _cleanup() -> None:
        db = SessionLocal()
        try:
            db.execute(delete(MorningPick).where(MorningPick.ts_code == CODE))
            db.execute(delete(TailPick).where(TailPick.ts_code == CODE))
            db.execute(delete(StrategyEvolution).where(StrategyEvolution.ts_code == CODE))
            db.execute(delete(KlineDaily).where(KlineDaily.ts_code == CODE))
            db.commit()
        finally:
            db.close()

    _cleanup()  # 幂等：清掉上一轮残留
    db = SessionLocal()
    try:
        for d in DAYS:
            db.add(KlineDaily(ts_code=CODE, trade_date=d, open=10.0, high=10.5, low=9.9,
                              close=10.0, pre_close=10.0, pct_chg=1.0))
        # pct_1d 已有值、pct_3d/5d 留空 ⇒ 三行都进待回填队列
        db.add(MorningPick(pick_date=D0, ts_code=CODE, symbol=SYM, close=10.0, pct_1d=5.0))
        db.add(TailPick(pick_date=D0, ts_code=CODE, symbol=SYM, close=10.0, pct_1d=3.0))
        db.add(StrategyEvolution(trade_date=D0, strategy_type="morning", symbol=SYM, ts_code=CODE, pct_1d=4.0))
        db.commit()
    finally:
        db.close()

    try:
        before = non_null_1d()

        # ① 模拟断网：前向收益一律取不到 ⇒ 守卫必须不写，非空值不得被 None 覆盖
        for mod in (morning_service, tail_service, evolution_service):
            monkeypatch.setattr(mod, "forward_return_pct", lambda *a, **k: None)
        _backfill_morning()
        _backfill_results()
        backfill_evolution()
        during = non_null_1d()
        for name in tables:
            assert during[name] >= before[name], (
                f"{name}.pct_1d 被覆盖成 None（取不到值仍写库）: {before[name]}→{during[name]}"
            )

        # ② 恢复真实收益函数，跑真回填：幂等，非空行数只增不减
        monkeypatch.undo()
        _backfill_morning()
        _backfill_results()
        backfill_evolution()
        after = non_null_1d()
        for name in tables:
            assert after[name] >= before[name], f"{name}.pct_1d 非空行数减少（回填写坏）: {before[name]}→{after[name]}"
    finally:
        _cleanup()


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
