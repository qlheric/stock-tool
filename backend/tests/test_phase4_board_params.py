# -*- coding: utf-8 -*-
"""D1 Phase 4 按板块回放参数进化（`20260926-1215` DSH 派单）验收测试。

覆盖派单 §三 的硬判据：
  ① 闸门等价：开关**关着**跑，`strategy_parameter` 仍只出现 `board='全部'` 的行；
     开关**打开**再跑，**只多出** board 行（原全局行逐键仍在）。
  ② 只对达标组生效：达标组落 board 参数，**不达标组不落**（整组跳过，不降门槛凑数）。
  ③ 回退链穷尽面：四级回退**各一例**（含最易漏的 `("全部", board, stype)`）。
  ④ `_board_of` 返回 `未分类` 的组**一律不落参数**（派单 §四）。

测试跑在**隔离测试库**上（`conftest.py` 保险丝），不触生产库、不激活任何开关的持久值
（`monkeypatch.setattr(settings, ...)` 用完即还原）。
"""
import hashlib
import json

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.board import StockBoard
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.strategy_parameter import StrategyParameter

DATES = ["2026-09-01", "2026-09-02", "2026-09-03",
         "2026-09-04", "2026-09-05", "2026-09-08"]
# 命中 screener_pullback 三个条件的票（ma_bullish + pullback_ma20 + volume_shrink）
HIT_CLOSE, HIT_MA20, HIT_VOLR = 8.05, 8.0, 0.5


def _ts(symbol: str) -> str:
    return f"{symbol}.SH"


def _seed_market(db, board_map: dict[str, str]) -> None:
    """造最小回放场：`board_map = {6位代码: 板块名 或 ""（空 = 不入 stock_board）}`。"""
    for sym, board in board_map.items():
        if board:
            db.add(StockBoard(symbol=sym, name=sym, board=board))
        ts = _ts(sym)
        for d in DATES:
            db.add(IndicatorDaily(
                ts_code=ts, trade_date=d,
                ma5=10.0, ma10=9.0, ma20=HIT_MA20, ma60=7.0,
                rsi14=50.0, vol_ratio=HIT_VOLR, kdj_k=30.0, kdj_d=20.0,
            ))
            db.add(KlineDaily(
                ts_code=ts, trade_date=d,
                open=8.0, high=8.1, low=7.95, close=HIT_CLOSE, pre_close=8.0,
                pct_chg=0.625, vol=1000.0, amount=1e6,
            ))
    db.commit()


def _boards(db) -> set:
    return {r[0] for r in db.execute(select(StrategyParameter.board)).fetchall()}


def _dump_sha(db) -> str:
    """`strategy_parameter` 全表 dump 的 sha256（派单 §三.② 的逐字节比对口径）。"""
    rows = db.execute(
        select(StrategyParameter.environment, StrategyParameter.board,
               StrategyParameter.strategy_type, StrategyParameter.params,
               StrategyParameter.sample_count)
        .order_by(StrategyParameter.id)
    ).fetchall()
    blob = json.dumps([list(r) for r in rows], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@pytest.fixture()
def market():
    """三组票：金融行业 3 只（达标）· 电子信息 1 只（不达标）· 未分类 3 只（无 board 映射）。"""
    import app.models.strategy_parameter  # noqa: F401  确保 ORM 已注册
    from app.services.strategy_evolve_params import _ensure_table

    db = SessionLocal()
    _ensure_table()
    db.query(StrategyParameter).delete()
    db.query(IndicatorDaily).delete()
    db.query(KlineDaily).delete()
    db.query(StockBoard).delete()
    db.commit()
    _seed_market(db, {
        "600001": "金融行业", "600002": "金融行业", "600003": "金融行业",
        "000001": "电子信息",
        "300001": "", "300002": "", "300003": "",  # 空 = 不写 stock_board ⇒ _board_of = 未分类
    })
    db.close()
    yield


# ---------------------------------------------------------------------------
# ① 开关默认关闭 + 闸门等价
# ---------------------------------------------------------------------------

def test_gate_defaults_off():
    """开关**默认关闭** —— 这是「落地不激活」的地基，必须先钉住。"""
    assert settings.phase4_board_params is False


def test_gate_off_only_quanbu_board_rows(market, monkeypatch):
    """闸门等价（关闭态）：`strategy_parameter` 里**只出现** `board='全部'` 的行。"""
    from app.services.strategy_evolve_params import evolve_parameters

    monkeypatch.setattr(settings, "phase4_board_params", False, raising=False)
    res = evolve_parameters(days=len(DATES), min_samples=5)
    db = SessionLocal()
    try:
        assert _boards(db) <= {"全部"}, "关闭态下出现了非「全部」的 board 行：%s" % _boards(db)
        envs = {r[0] for r in db.execute(select(StrategyParameter.environment)).fetchall()}
        assert envs <= {"全部"}, "关闭态下 environment 应恒为「全部」，实测 %s" % envs
        # 结果键必须是裸 strategy_type（原返回结构）
        assert all("|" not in k for k in res), "关闭态结果键被污染：%s" % list(res)
    finally:
        db.close()


def test_gate_off_is_idempotent(market, monkeypatch):
    """关闭态连跑两次 ⇒ 全表 dump 逐字节一致（幂等 · 可复算 md5）。"""
    from app.services.strategy_evolve_params import evolve_parameters

    monkeypatch.setattr(settings, "phase4_board_params", False, raising=False)
    evolve_parameters(days=len(DATES), min_samples=5)
    db = SessionLocal()
    try:
        first = _dump_sha(db)
    finally:
        db.close()
    evolve_parameters(days=len(DATES), min_samples=5)
    db = SessionLocal()
    try:
        assert _dump_sha(db) == first, "关闭态不幂等：两次跑出的 strategy_parameter 不一致"
    finally:
        db.close()


def test_gate_on_adds_board_rows_only(market, monkeypatch):
    """闸门等价（真链路）：开启态**不吞**关闭态原有的行（`off_rows ⊆ on_rows`）。

    「只多出 board 行」的**正向**验证在 `test_board_rows_only_added_by_gate_on`（确定性夹具）——
    真链路上搜索器是否真的产出"更优参数"取决于数据，不能拿来做等价判据。
    """
    from app.services.strategy_evolve_params import evolve_parameters

    monkeypatch.setattr(settings, "phase4_board_params", False, raising=False)
    evolve_parameters(days=len(DATES), min_samples=5)
    db = SessionLocal()
    try:
        off_rows = {(r[0], r[1], r[2]) for r in db.execute(
            select(StrategyParameter.environment, StrategyParameter.board,
                   StrategyParameter.strategy_type)).fetchall()}
    finally:
        db.close()

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    evolve_parameters(days=len(DATES), min_samples=5, environment="震荡")
    db = SessionLocal()
    try:
        on_rows = {(r[0], r[1], r[2]) for r in db.execute(
            select(StrategyParameter.environment, StrategyParameter.board,
                   StrategyParameter.strategy_type)).fetchall()}
    finally:
        db.close()

    assert off_rows <= on_rows, "开启态吞掉了关闭态原有的行：%s" % (off_rows - on_rows)


# ---------------------------------------------------------------------------
# ② 只对达标组生效（确定性夹具：直喂 day_data + 强制网格穷举回退，绕开 optuna 随机性）
# ---------------------------------------------------------------------------

def _det_replay():
    """确定性回放场：`screener_oversold_bounce` 的 `rsi_oversold.threshold` 有明确更优解。

    - 金融行业：`600001-600003` rsi=25（亏）· `600004-600006` rsi=18（赚）
      ⇒ 默认 threshold=30 命中 6 只（18 样本 / 胜率 16.7%）；
        threshold=20 只命中 rsi<20 的 3 只（9 样本 / 胜率 100%）⇒ **更优，必落库**。
    - 电子信息：`000001` rsi=25 单只 ⇒ 3 样本 < min_samples ⇒ **整组跳过**。
    返回 `(day_data, pct3, dates, 金融票池)`。
    """
    import types

    def _ind(rsi: float):
        return types.SimpleNamespace(rsi14=rsi, kdj_k=30.0, kdj_d=20.0,
                                     vol_ratio=1.0, ma20=None, ma5=None, ma10=None, ma60=None)

    dates = ["2026-09-01", "2026-09-02", "2026-09-03"]
    losers = [f"60000{i}.SH" for i in (1, 2, 3)]     # rsi=25 ⇒ 默认命中、亏
    winners = [f"60000{i}.SH" for i in (4, 5, 6)]    # rsi=18 ⇒ 默认命中、赚；threshold=20 仍命中
    other = ["000001.SZ"]                            # 不达标组（单只）
    ind = {t: _ind(25.0) for t in losers}
    ind.update({t: _ind(18.0) for t in winners})
    ind.update({t: _ind(25.0) for t in other})
    day_data, pct3 = {}, {}
    for d in dates:
        day_data[d] = {"ind": dict(ind), "kctx": {t: {"close": 10.0} for t in ind}}
        pct3[d] = {**{t: -5.0 for t in losers}, **{t: 5.0 for t in winners}, **{t: -5.0 for t in other}}
    return day_data, pct3, dates, set(winners) | set(losers)


@pytest.fixture()
def no_optuna(monkeypatch):
    """强制 `_search_and_store` 的 Optuna 分支不可用 ⇒ 走**确定性**网格穷举回退。

    本组测试验的是**分组与闸门**，不是搜索器；让搜索器随机化 = 让判据抖动
    （`v1.8.63①`「会抖的读数不是读数」）。
    """
    import sys

    monkeypatch.setitem(sys.modules, "optuna", None)


def test_board_rows_only_added_by_gate_on(no_optuna, monkeypatch):
    """开启态**只多出** board 行：结果集 = 关闭态行 ∪ 新增 board 行（无重叠、无吞噬）。"""
    from app.services import strategy_evolve_params as sep

    day_data, pct3, dates, pool = _det_replay()
    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    monkeypatch.setattr(sep, "_board_pools", lambda db, dd, ds: {"金融行业": pool})
    db = SessionLocal()
    try:
        # 两态**各自独立**跑（同一张表连着跑会互相污染：先落的总参数会成为后一态的
        # `('全部','全部',stype)` 回退命中项 ⇒ 基线被前一次结果替换。真实部署里开关只有一态。）
        _clean(db)
        sep._evolve_by_strategy(db, day_data, pct3, dates, 5)
        db.commit()
        off_rows = {(r[0], r[1], r[2]) for r in db.execute(
            select(StrategyParameter.environment, StrategyParameter.board,
                   StrategyParameter.strategy_type)).fetchall()}
        assert off_rows, "关闭态路径一行都没落 ⇒ 夹具失效，后面的比较没有意义"

        _clean(db)
        res = sep._evolve_by_board(db, day_data, pct3, dates, 5, "震荡")
        db.commit()
        on_rows = {(r[0], r[1], r[2]) for r in db.execute(
            select(StrategyParameter.environment, StrategyParameter.board,
                   StrategyParameter.strategy_type)).fetchall()}
    finally:
        db.close()

    new = on_rows - off_rows
    assert new, "开启态没有新增任何行（改动没生效）"
    assert all(b == "金融行业" for _, b, _ in new), "新增行里混进了非目标板块：%s" % new
    assert all("|" in k for k in res), "开启态结果键应为 env|board|stype：%s" % list(res)


def test_only_qualified_group_gets_board_params(no_optuna, monkeypatch):
    """达标组（金融行业，9 样本）落 board 行；不达标组（电子信息，3 样本）**整组跳过**。"""
    from app.services import strategy_evolve_params as sep

    day_data, pct3, dates, pool = _det_replay()
    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    monkeypatch.setattr(sep, "_board_pools",
                        lambda db, dd, ds: {"金融行业": pool, "电子信息": {"000001.SZ"}})
    db = SessionLocal()
    try:
        _clean(db)
        sep._evolve_by_board(db, day_data, pct3, dates, 5, "震荡")
        db.commit()
        got = {(r[0], r[1], r[2]) for r in db.execute(
            select(StrategyParameter.environment, StrategyParameter.board,
                   StrategyParameter.strategy_type)).fetchall()}
    finally:
        db.close()
    boards = {b for _, b, _ in got}
    assert "金融行业" in boards, "达标组未落 board 参数：%s" % got
    assert "电子信息" not in boards, "不达标组（样本 < min_samples）不该落参数：%s" % got


def test_unclassified_never_saved(market, monkeypatch):
    """`_board_of` 返回 `未分类` 的票组**一律不落参数**（派单 §四）。"""
    from app.services.strategy_evolve_params import evolve_parameters

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    evolve_parameters(days=len(DATES), min_samples=5, environment="震荡")
    db = SessionLocal()
    try:
        boards = _boards(db)
    finally:
        db.close()
    assert "未分类" not in boards, "「未分类」组落了参数，违反派单 §四：%s" % boards


def test_board_pools_excludes_unclassified(market):
    """单元：`_board_pools` 不把 `未分类` 票放进任何池。"""
    from app.services.strategy_evolve_params import _board_pools, _prepare_replay

    db = SessionLocal()
    try:
        dates, day_data, _ = _prepare_replay(db, len(DATES))
        pools = _board_pools(db, day_data, dates)
    finally:
        db.close()
    assert "未分类" not in pools
    assert pools["金融行业"] == {_ts("600001"), _ts("600002"), _ts("600003")}
    assert _ts("300001") not in {t for v in pools.values() for t in v}, "未分类票混进了池"


# ---------------------------------------------------------------------------
# ③ 回退链穷尽面（四级各一例）
# ---------------------------------------------------------------------------

def _put(db, env: str, board: str, stype: str, params: dict) -> None:
    db.add(StrategyParameter(
        environment=env, board=board, strategy_type=stype,
        params=json.dumps(params, ensure_ascii=False),
        default_params="{}", sample_count=1, updated_round=1, last_updated="",
    ))
    db.commit()


def _clean(db) -> None:
    db.query(StrategyParameter).delete()
    db.commit()


@pytest.mark.parametrize("stype,l1,l2,l3,l4", [
    # 四级各一例：只给第 N 级落行 ⇒ 必须命中该级
    ("screener_pullback", True, False, False, False),
    ("screener_pullback", False, True, False, False),
    ("screener_pullback", False, False, True, False),   # ← 最易漏的 ("全部", board, stype)
    ("screener_pullback", False, False, False, True),
])
def test_fallback_chain_four_levels(stype, l1, l2, l3, l4, monkeypatch):
    """四级回退链：`(env,board)` → `(env,全部)` → `(全部,board)` → `(全部,全部)`，各一例。"""
    from app.services.strategy_evolve_params import get_strategy_params

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    db = SessionLocal()
    try:
        _clean(db)
        want = None
        if l1:
            _put(db, "震荡", "金融行业", stype, {"L": 1}); want = 1
        if l2:
            _put(db, "震荡", "全部", stype, {"L": 2}); want = 2
        if l3:
            _put(db, "全部", "金融行业", stype, {"L": 3}); want = 3
        if l4:
            _put(db, "全部", "全部", stype, {"L": 4}); want = 4
    finally:
        db.close()
    got = get_strategy_params(stype, "金融行业", "震荡")
    assert got.get("L") == want, "回退链错级：期望 L%d，实得 %r" % (want, got)


def test_fallback_returns_empty_when_nothing(market, monkeypatch):
    """四级全无 ⇒ 返回空（调用方用内置默认值），不编数。"""
    from app.services.strategy_evolve_params import get_strategy_params

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    db = SessionLocal()
    try:
        _clean(db)
    finally:
        db.close()
    assert get_strategy_params("screener_pullback", "金融行业", "震荡") == {}


def test_gate_off_reads_legacy_two_levels(market, monkeypatch):
    """关闭态：**不筛 environment** —— 旧两级路径逐字保留（否则改造后行为会变）。"""
    from app.services.strategy_evolve_params import get_strategy_params

    db = SessionLocal()
    try:
        _clean(db)
        _put(db, "震荡", "全部", "screener_pullback", {"L": 9})
    finally:
        db.close()
    monkeypatch.setattr(settings, "phase4_board_params", False, raising=False)
    assert get_strategy_params("screener_pullback") == {"L": 9}, "关闭态应能读到该行（不筛 environment）"


def test_gate_on_prefers_exact_env(market, monkeypatch):
    """开启态：精确 `(env,board,stype)` 优先于 `('全部','全部',stype)`。"""
    from app.services.strategy_evolve_params import get_strategy_params

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    db = SessionLocal()
    try:
        _clean(db)
        _put(db, "全部", "全部", "screener_pullback", {"L": 4})
        _put(db, "震荡", "金融行业", "screener_pullback", {"L": 1})
    finally:
        db.close()
    assert get_strategy_params("screener_pullback", "金融行业", "震荡") == {"L": 1}


# ---------------------------------------------------------------------------
# ④ 票池过滤真的生效（`allow` 是 Phase 4 的承重墙）
# ---------------------------------------------------------------------------

def test_evaluate_params_allow_filters_pool(market):
    """`allow` 给定时只统计池内票；`None` 时统计全市场（旧行为）。"""
    from app.services.screener_service import STRATEGIES
    from app.services.strategy_evolve_params import (
        _COND_DEFAULTS, _evaluate_params, _prepare_replay,
    )

    db = SessionLocal()
    try:
        dates, day_data, pct3 = _prepare_replay(db, len(DATES))
    finally:
        db.close()
    conds = STRATEGIES["pullback"]["conditions"]
    params = {c: dict(v) for c, v in _COND_DEFAULTS.items()}

    n_all, *_ = _evaluate_params(day_data, pct3, dates, conds, params, None)
    n_fin, *_ = _evaluate_params(day_data, pct3, dates, conds, params, {_ts("600001")})
    assert n_all > 0, "全市场基线为 0 ⇒ 夹具没造出命中，后面的断言都是空的"
    assert 0 < n_fin < n_all, "allow 未生效：池内 %d vs 全市场 %d" % (n_fin, n_all)


def test_search_skips_below_threshold_group(market, monkeypatch):
    """整组跳过：`allow` 非空且默认样本 < min_samples ⇒ 该组不落任何行。"""
    from app.services import strategy_evolve_params as sep

    monkeypatch.setattr(settings, "phase4_board_params", True, raising=False)
    db = SessionLocal()
    try:
        dates, day_data, pct3 = sep._prepare_replay(db, len(DATES))
        # 阈值设得比任何组都大 ⇒ 全部组都应被跳过（不落行）
        res = sep._search_and_store(db, day_data, pct3, dates, 10 ** 6,
                                    [("震荡", "金融行业", {_ts("600001")}, "screener_pullback",
                                      sep.PARAM_GRID["screener_pullback"])])
        db.commit()
        rows = db.execute(select(StrategyParameter)).scalars().all()
    finally:
        db.close()
    assert res == {} and not rows, "整组跳过的分支没生效：%s / %d 行" % (res, len(rows))
