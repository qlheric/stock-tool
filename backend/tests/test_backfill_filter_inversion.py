"""回归：`backfill_evolution()` 待回填队列过滤**反转**（P0，2026-09-14 单 `20260914-2035`）。

缺陷（DSH 亲验）：过滤条件写成 `~exists()` ⇒ 队列里装的正是「选股日**无** K 线、永远填不上」
的行，而真正该补的（选股日**有** K 线、窗口已满）被整批排除 ⇒ 每晚白跑。
本测试**修前 FAIL / 修后 PASS**：

- 修前：`filled == 0`（A 行被 `~exists` 排除、B 行虽入队但 `sel_row is None` 直接 `continue`）
- 修后：`filled == 1`（A 行入队并回填 1/3/5 日）

隔离：全程 **`sqlite://` 内存临时库**（`StaticPool` 保证同一内存库跨连接可见），
**不写生产库、不写测试库**；只 patch `evolution_service.SessionLocal`，
**被测函数本体一字未改**（被测即生产代码）。
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BASE_DATE = "2026-09-07"
# 选股日之后的 5 个交易日 ⇒ 1/3/5 日窗口全部灌满
NEXT_DAYS = ["2026-09-08", "2026-09-09", "2026-09-10", "2026-09-11", "2026-09-14"]


def _temp_session_maker():
    """建一个只含本用例所需两张表的**内存**库，返回 (engine, sessionmaker)。"""
    from app.core.database import Base
    from app.models.evolution import StrategyEvolution
    from app.models.kline import KlineDaily

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # 内存库：不共享连接就等于每连接一个新空库
    )
    Base.metadata.create_all(
        engine, tables=[StrategyEvolution.__table__, KlineDaily.__table__]
    )
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed(sm) -> None:
    """造两行候选：A = 选股日有 K 线（应补）；B = 选股日无 K 线（应排除）。"""
    from app.models.evolution import StrategyEvolution
    from app.models.kline import KlineDaily

    db = sm()
    try:
        # A：选股日当天有 K 线 ⇒ 可测；后续 5 日 pct_chg 各 +1% ⇒ 1/3/5 日均可算出值
        db.add(
            StrategyEvolution(
                trade_date=BASE_DATE, strategy_type="screener_test",
                symbol="000001", ts_code="000001.SZ", name="A有K线", created_at="",
            )
        )
        db.add(
            KlineDaily(ts_code="000001.SZ", trade_date=BASE_DATE, close=10.0, pre_close=10.0, pct_chg=0.0)
        )
        for i, d in enumerate(NEXT_DAYS, start=1):
            db.add(
                KlineDaily(
                    ts_code="000001.SZ", trade_date=d,
                    close=10.0 + i, pre_close=10.0 + i - 1, pct_chg=1.0,
                )
            )
        # B：选股日当天**没有** K 线（停牌不可测）⇒ 永远填不上，必须被摘掉
        db.add(
            StrategyEvolution(
                trade_date=BASE_DATE, strategy_type="screener_test",
                symbol="000002", ts_code="000002.SZ", name="B无K线", created_at="",
            )
        )
        db.commit()
    finally:
        db.close()


def test_pending_keeps_rows_with_kline(monkeypatch):
    """选股日**有** K 线的行必须进队列并被回填；无 K 线的行必须被排除且保持原值。"""
    from app.models.evolution import StrategyEvolution
    from app.services import evolution_service

    _engine, sm = _temp_session_maker()
    _seed(sm)
    monkeypatch.setattr(evolution_service, "SessionLocal", sm)

    filled = evolution_service.backfill_evolution()

    assert filled == 1, (
        f"选股日有 K 线的行应且仅应被回填 1 行，实得 filled={filled} "
        f"（filled=0 ⇒ 过滤仍是 `~exists()` 的旧语义）"
    )

    db = sm()
    try:
        a = db.query(StrategyEvolution).filter_by(symbol="000001").one()
        b = db.query(StrategyEvolution).filter_by(symbol="000002").one()
        assert (a.pct_1d, a.pct_3d, a.pct_5d) != (None, None, None), "A 行 1/3/5 日应被回填"
        assert a.pct_5d is not None, "窗口已满，pct_5d 应算出值"
        # B 行：被排除在队列之外 ⇒ 三个字段全程保持 None（也**不得**被写成别的值）
        assert (b.pct_1d, b.pct_3d, b.pct_5d) == (None, None, None), (
            "选股日无 K 线的行应被排除、保持原值（旧代码把它塞进队列是缺陷本体）"
        )
    finally:
        db.close()
