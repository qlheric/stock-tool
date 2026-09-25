"""前向收益复权口径回归测试（派单 `20260911-2015` 第 2 项 —— **修复前必须 FAIL**）。

真实数据（生产库 `kline_daily`，`301237.SZ`，DSH 2026-09-11 20:10 亲查）：

| trade_date | close | pct_chg  | pre_close |
|---|---|---|---|
| 2026-08-31 | 54.66 | +0.6074% | 54.33 |
| 2026-09-01 | 38.80 | **-1.2723%** | 39.30 |

08-31 → 09-01 是除权点：`close` 是「前复权快照 + 之后裸价追加」的**混合序列**，
裸价直接从 54.66 掉到 38.80（**-29.0%**），而同日真实涨跌 `pct_chg` = **-1.27%**。

⇒ 旧口径 `close[t+1]/close[t]-1` = **-29.02%（假暴跌）**；
   新口径 `Π(1+pct_chg/100)-1` = **-1.27%（真值）**。
"""
import pytest

from app.services.forward_return import forward_return_pct


class _K:
    """最小 K 线替身（只要数值属性，避免为一个口径测试拉起整条 ORM 链）。"""

    def __init__(self, close, pct_chg=None, pre_close=None, high=None):
        self.close = close
        self.pct_chg = pct_chg
        self.pre_close = pre_close
        self.high = high


def test_new_caliber_does_not_produce_fake_crash():
    """新口径在真实除权点上给出 -1.27%，不产生假暴跌。"""
    rows = [_K(close=38.80, pct_chg=-1.2723, pre_close=39.30)]
    assert forward_return_pct(rows, 1) == pytest.approx(-1.27, abs=0.01)


def test_old_caliber_would_produce_fake_crash():
    """对照断言：证明上一条不是恒真 —— 旧 close 比值口径在同一天给出 -29%。"""
    assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02


def test_multi_day_compounds_daily_not_endpoint():
    """3/5 日必须逐日累乘 pct_chg，而不是取第 N 日端点 close。"""
    rows = [
        _K(close=0, pct_chg=10.0),
        _K(close=0, pct_chg=-10.0),
        _K(close=0, pct_chg=5.0),
    ]
    expected = round((1.1 * 0.9 * 1.05 - 1) * 100, 2)
    assert forward_return_pct(rows, 3) == pytest.approx(expected, abs=0.01)
    # 端点法（旧口径的 3 日形态）会给出不同值 —— 证明累乘与端点不是同一件事
    assert forward_return_pct(rows, 3) != pytest.approx(round((1.05 - 1) * 100, 2), abs=0.01)


def test_insufficient_rows_returns_none():
    """窗口未满返回 None（调用方据此不写库，保持原语义）。"""
    assert forward_return_pct([_K(close=1, pct_chg=1.0)], 3) is None
    assert forward_return_pct([], 1) is None


def test_fallback_to_close_over_pre_close_when_pct_chg_missing():
    """pct_chg 缺失时退化用同日 close/pre_close - 1（同日比值不跨除权日，安全）。"""
    rows = [_K(close=39.30, pct_chg=None, pre_close=38.80)]
    assert forward_return_pct(rows, 1) == pytest.approx(round((39.30 / 38.80 - 1) * 100, 2), abs=0.01)


# ---------------------------------------------------------------------------
# 第二层：走**生产回填路径**（evolution_service.backfill_evolution）的端到端断言。
# 纯函数绿不代表生产调用点改了 —— 这一层堵的是「改了 helper、调用点还留着旧算法」。
# ---------------------------------------------------------------------------

CODE = "TESTFR.SZ"  # 专用合成代码（沿用 TEST00.SH 的避撞车约定）


@pytest.fixture()
def _ex_rights_data(test_db_guard):
    """写入真实除权样本（值取自生产库 301237.SZ 2026-08-31/09-01），用完清理。"""
    from app.core.database import SessionLocal
    from app.models.evolution import StrategyEvolution
    from app.models.kline import KlineDaily

    db = SessionLocal()
    try:
        test_db_guard(db)
        db.add(KlineDaily(ts_code=CODE, trade_date="2026-08-31", open=54.33, high=55.0,
                          low=54.0, close=54.66, pre_close=54.33, pct_chg=0.6074))
        db.add(KlineDaily(ts_code=CODE, trade_date="2026-09-01", open=39.0, high=39.5,
                          low=38.5, close=38.80, pre_close=39.30, pct_chg=-1.2723))
        db.add(StrategyEvolution(trade_date="2026-08-31", strategy_type="caliber_test",
                                 symbol="TESTFR", ts_code=CODE, name="口径测试"))
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)
        db.query(KlineDaily).filter(KlineDaily.ts_code == CODE).delete()
        db.query(StrategyEvolution).filter(StrategyEvolution.ts_code == CODE).delete()
        db.commit()
    finally:
        db.close()


def test_backfill_evolution_uses_cumulative_caliber(_ex_rights_data):
    """生产回填路径跨除权日给出 -1.27%（旧口径会给 -29.02% 假暴跌）。"""
    from app.core.database import SessionLocal
    from app.models.evolution import StrategyEvolution
    from app.services.evolution_service import backfill_evolution

    backfill_evolution()

    db = SessionLocal()
    try:
        ev = (
            db.query(StrategyEvolution)
            .filter(StrategyEvolution.ts_code == CODE)
            .one()
        )
        assert ev.pct_1d == pytest.approx(-1.27, abs=0.01), f"实际 {ev.pct_1d}"
        # 对照：旧口径在同一份数据上必然给出假暴跌（证明上面不是恒真断言）
        assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 第三层：尾盘宝 / 明日关注两条回填路径（派单 `20260911-2150` 第①项 —— 剩余漏点）。
# 同一除权样本，分别喂给两条生产回填函数，钉死「改 helper 忘改调用点」。
# ---------------------------------------------------------------------------


@pytest.fixture()
def _ex_rights_tail_watch(test_db_guard):
    """同一条真实除权样本（301237.SZ 08-31/09-01），喂 tail_pick + watch_pick。"""
    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily
    from app.models.tail_pick import TailPick
    from app.models.watch_pick import WatchPick

    db = SessionLocal()
    try:
        test_db_guard(db)
        db.add(KlineDaily(ts_code=CODE, trade_date="2026-08-31", open=54.33, high=55.0,
                          low=54.0, close=54.66, pre_close=54.33, pct_chg=0.6074))
        db.add(KlineDaily(ts_code=CODE, trade_date="2026-09-01", open=39.0, high=39.5,
                          low=38.5, close=38.80, pre_close=39.30, pct_chg=-1.2723))
        db.add(TailPick(pick_date="2026-08-31", ts_code=CODE, symbol="TESTFR",
                        name="口径测试", close=54.66))
        db.add(WatchPick(watch_date="2026-08-31", ts_code=CODE, symbol="TESTFR",
                         name="口径测试", source="caliber_test", close=54.66))
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)
        db.query(KlineDaily).filter(KlineDaily.ts_code == CODE).delete()
        db.query(TailPick).filter(TailPick.ts_code == CODE).delete()
        db.query(WatchPick).filter(WatchPick.ts_code == CODE).delete()
        db.commit()
    finally:
        db.close()


def test_tail_backfill_uses_cumulative_caliber(_ex_rights_tail_watch):
    """尾盘宝回填：跨除权日给 -1.27%（旧 close 端点比值会给 -29.02% 假暴跌）。"""
    from app.core.database import SessionLocal
    from app.models.tail_pick import TailPick
    from app.services.tail_service import _backfill_results

    _backfill_results()

    db = SessionLocal()
    try:
        p = db.query(TailPick).filter(TailPick.ts_code == CODE).one()
        assert p.pct_1d == pytest.approx(-1.27, abs=0.01), f"实际 {p.pct_1d}"
        # 窗口未满 ⇒ 3/5 日保持 None（原语义：取不到 K 线就不写）
        assert p.pct_3d is None and p.pct_5d is None
        # 对照：旧口径在同一份数据上必然给出假暴跌
        assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02
    finally:
        db.close()


def test_watch_backfill_uses_cumulative_caliber(_ex_rights_tail_watch):
    """明日关注回填：同一样本、同一期望值（两条路径不得各自为政）。"""
    from app.core.database import SessionLocal
    from app.models.watch_pick import WatchPick
    from app.services.tomorrow_watch_service import _backfill_watch

    _backfill_watch()

    db = SessionLocal()
    try:
        p = db.query(WatchPick).filter(WatchPick.ts_code == CODE).one()
        assert p.pct_1d == pytest.approx(-1.27, abs=0.01), f"实际 {p.pct_1d}"
        assert p.pct_3d is None and p.pct_5d is None
        assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02
    finally:
        db.close()
