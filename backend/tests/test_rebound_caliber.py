"""A杀反抽 · **一行内口径自洽不变量**（派单 `20260925-1853` §三）。

病：`_refresh_existing_watch` 历史上只写回撤/目标价、**从不回写 `peak_high`**
⇒ 池内除权后同一行出现「两把尺子」（库存峰值旧口径、回撤/目标价新口径）。

本文件三条判据（对应派单 §三.1/2/3）：
1. `test_dividend_in_pool_row_stays_single_caliber` —— **构造必然发生的输入**：
   在池票遇到除权（`pre_close != 前日 close`）⇒ 刷新后**同一行同口径**；
2. `test_negative_control_no_dividend_bit_identical` —— **阴性对照**：
   无除权且在池票刷新前后**逐位一致**（`peak_high` 一位不动）；
3. `test_audit_flags_mixed_row` —— **能红断言**：
   手工造一行混口径 ⇒ 不变量**必须失败**（否则这条不变量是装饰品）。

夹具构造要点：`pre_close` 列**必须显式给出**（生产 `_load_kline` 就带该列），
且「无企业行为」时令 `pre_close_i == close_{i-1}` ⇒ `_adjust_factors` 的连乘比值
恰为 `1.0` ⇒ 阴性对照才能做到**逐位一致**（判据 2 的口径，见 `_adjust_factors` docstring）。
"""
import datetime as dt

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.rebound_trigger import ReboundTrigger
from app.models.rebound_watch import ReboundWatch
from app.services import rebound_service as rs

CODE = "999902.SZ"  # `9999%` 前缀：由本模块 cleanup 兜底删除，不碰真股票
NAME = "口径测试股"


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    """模块级清理：只删本模块 seed 的 `9999%` 行（真隔离由 conftest 测试库保证）。"""
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)
        db.query(ReboundWatch).filter(ReboundWatch.ts_code.like("9999%")).delete()
        db.query(ReboundTrigger).filter(ReboundTrigger.ts_code.like("9999%")).delete()
        db.commit()
    finally:
        db.close()


def _build_df(dividend: bool):
    """构造 140 交易日 K 线；`dividend=True` 时在**60 日窗口内**注入一次除权（10送10）。

    除权日 `EX_IDX` 起：全部价格**减半**，`pre_close = 前日 close / 2`（送转的真实形态）。
    ⇒ 除权前的高点若不折到新基准，会被读成「两倍高」的假峰值。
    """
    import pandas as pd

    ex_idx = 130
    dates = pd.date_range(end=dt.date(2026, 9, 25), periods=140, freq="B")
    rows = []
    price = 8.0
    for i, d in enumerate(dates):
        if i < 120:
            pct = 0.0
        elif i < 126:
            pct = 10.0  # 连板拉升 → 真峰值落在此段
        elif i < ex_idx:
            pct = -3.0
        else:
            pct = -1.5
        ex_today = dividend and i == ex_idx  # **只在除权日当天**折半一次（不是每天）
        # 价格：除权日先按送转比例折半（机械跳空），再走当日真实涨跌
        raw = price / 2.0 if ex_today else price
        close = raw * (1 + pct / 100.0)
        pre = price / 2.0 if ex_today else price  # 送转日 pre_close 是摊薄后的价
        rows.append(
            {
                "date": d.strftime("%Y-%m-%d"),
                "open": close * 0.99,
                "high": close * 1.02,
                "low": close * 0.98,
                "close": close,
                "pre_close": pre,
                "pct_chg": pct,
                "vol": 10000 if i < 126 else 50000,
                "amount": 1e7 if i < 126 else 5e7,
            }
        )
        price = close
    return pd.DataFrame(rows)


def _seed_row(peak_high: float, drawdown_now: float, status: str = "deep", **kw):
    """往池里 seed 一行（其余价格块字段与 `peak_high` 同批给，便于构造混口径）。"""
    db = SessionLocal()
    try:
        db.query(ReboundWatch).filter(ReboundWatch.ts_code == CODE).delete()
        db.add(
            ReboundWatch(
                ts_code=CODE,
                symbol="999902",
                name=NAME,
                max_limit_days=8,
                cum10_max=160.0,
                amount_ratio=3.5,
                peak_high=peak_high,
                status=status,
                added_date="2026-08-01",
                last_check_date="2026-09-24",
                drawdown_now=drawdown_now,
                rsi_now=40.0,
                volume_ratio_now=1.2,
                crash_count=1,
                drop_days=3,
                target_price=kw.get("target_price", peak_high * 0.7),
                stop_price=kw.get("stop_price", peak_high * 0.5),
            )
        )
        db.commit()
    finally:
        db.close()


def _read_row():
    db = SessionLocal()
    try:
        return db.execute(select(ReboundWatch).where(ReboundWatch.ts_code == CODE)).scalar_one_or_none()
    finally:
        db.close()


def _refresh_with(df, monkeypatch):
    """打桩 `_load_kline` ⇒ 跑真实的 `_refresh_existing_watch`（走生产代码路径）。"""
    monkeypatch.setattr(rs, "_load_kline", lambda ts_code, days=180: df)
    rows = [w for w in rs._load_watch_all() if w.ts_code == CODE]
    assert rows, "seed 行未读到"
    return rs._refresh_existing_watch(rows, {}, dt.date.today().isoformat())


def test_dividend_in_pool_row_stays_single_caliber(monkeypatch):
    """判据 1：在池票遇除权 ⇒ 刷新后同一行同口径（四处由同一 `st` 落库）。"""
    df = _build_df(dividend=True)
    st = rs._advance_status(df, CODE, NAME)
    assert st["peak_high"] is not None

    # seed 一行**旧口径**（峰值取两倍 = 除权前的假高点；回撤也取一个陈旧值）
    _seed_row(peak_high=st["peak_high"] * 2.0, drawdown_now=-55.0)

    written = _refresh_with(df, monkeypatch)
    assert CODE in written, "除权 + 陈旧行 ⇒ 刷新必须真的写这一行（否则本测试没测到东西）"

    row = _read_row()
    # 同一行、同一批：四处逐位等于本次 `st`
    assert row.peak_high == st["peak_high"]
    assert row.drawdown_now == st["drawdown"]
    assert row.target_price == st["target_price"]
    assert row.stop_price == st["stop_price"]
    # 不变量：审计必须绿
    cal = rs.audit_watch_caliber({CODE: st})
    assert cal["mixed"] == 0, "混口径未被修掉：%s" % cal["rows"]
    assert cal["checked"] == 1


def test_negative_control_no_dividend_bit_identical(monkeypatch):
    """判据 2：无除权在池票 ⇒ 刷新前后**逐位一致**（`peak_high` 一位不动）。"""
    df = _build_df(dividend=False)
    st = rs._advance_status(df, CODE, NAME)
    # 无企业行为 ⇒ `pre_close_i == close_{i-1}` ⇒ 复权因子恒 1.0
    assert list(df["pre_close"][1:]) == list(df["close"][:-1]), "夹具本身破坏了阴性对照前提"

    # seed 一行**已经是**本次 st（状态与回撤都不变 ⇒ 生产分支不该写）
    _seed_row(
        peak_high=st["peak_high"],
        drawdown_now=st["drawdown"],
        status=st["status"],
        target_price=st["target_price"],
        stop_price=st["stop_price"],
    )
    before = _read_row()
    snap = {c: getattr(before, c) for c, _ in rs._CALIBER_FIELDS}

    written = _refresh_with(df, monkeypatch)
    assert written == {}, "状态与回撤都没变 ⇒ 不该写盘（否则阴性对照失去意义）"

    after = _read_row()
    for col in ("peak_high", "drawdown_now", "target_price", "stop_price"):
        assert getattr(after, col) == snap[col], "阴性对照被破坏：%s 变了" % col


def test_mixed_row_with_unchanged_status_self_heals(monkeypatch):
    """判据 1b：**已混口径**的行，即使 `status`/`drawdown` 没变，也必须被刷新治回同口径。

    这条测的是写盘守卫的形状：若守卫只看 `status`/`drawdown`，本行的 `peak_high`
    会被 `continue` 跳过 ⇒ 永不自愈，且因不进 `written` ⇒ 永不被审计（静默漏）。
    """
    df = _build_df(dividend=False)
    st = rs._advance_status(df, CODE, NAME)
    # 四处里有三处已经是本次 st（status/drawdown/target/stop 全等 ⇒ 只看这两项会 continue），
    # 唯独 `peak_high` 是旧口径 ⇒ 正是「混口径且未被审计覆盖」的形态
    _seed_row(
        peak_high=st["peak_high"] * 2.0,
        drawdown_now=st["drawdown"],
        status=st["status"],
        target_price=st["target_price"],
        stop_price=st["stop_price"],
    )
    written = _refresh_with(df, monkeypatch)
    assert CODE in written, "混口径行未被刷新 ⇒ 守卫太窄（只看 status/drawdown）"
    row = _read_row()
    assert row.peak_high == st["peak_high"], "混口径未被治回"
    assert rs.audit_watch_caliber({CODE: st})["mixed"] == 0


def test_audit_flags_mixed_row():
    """判据 3：能红断言 —— 手工造一行混口径 ⇒ 不变量**必须失败**。"""
    st = {
        "peak_high": 10.0,
        "drawdown": -20.0,
        "target_price": 9.0,
        "stop_price": 7.0,
    }
    # 库里峰值留旧口径（20.0），其余三处已是新口径 ⇒ 正是本单要治的形态
    _seed_row(peak_high=20.0, drawdown_now=st["drawdown"],
              target_price=st["target_price"], stop_price=st["stop_price"])

    cal = rs.audit_watch_caliber({CODE: st})
    assert cal["mixed"] == 1, "混口径没被审计抓到 ⇒ 这条不变量不会红，是装饰品"
    assert cal["rows"][0]["fields"] == ["peak_high"]
    assert cal["checked"] == 0
