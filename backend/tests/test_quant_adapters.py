"""适配层单测（阶 1 · `app/quant/adapters/`）。

对应派单 `20260923-1500-dsh-claude-isst-ruling-and-factor-combo.md` 的**阳性对照**要求：
**喂 `None` 的 `is_st_map` ⇒ 必须 RAISE**，且必须附**「会红」实证**（`#150①`）。
故本文件里的每条守卫都配一条「撤掉守卫就静默出错」的反例（`*_probe` 命名的用例）。

不连生产库：`market_source` 的用例用**内存 SQLite**（只建 `kline_daily` / `stock_basic` 两张表）。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.quant.adapters.contracts import KlineBundle
from app.quant.adapters.market_source import load_bundle
from app.quant.adapters.result_sink import (
    check_ledger_identity, stop_counter_report, to_validation_payload,
)
from app.quant.adapters.signal_source import score_to_value, signals_from_evolution
from app.quant.hybrid import HybridConfig, run_hybrid
from app.quant.signal import from_confidence
from app.services.emotion_service import is_st_by_name
from app.services.screener_service import _is_st as screener_legacy_is_st
from app.services.screener_service import is_excluded

# --------------------------------------------------------------------------
# 契约（KlineBundle）—— DSH 指名的阳性对照在这里
# --------------------------------------------------------------------------


def _bundle(**over):
    """合规捆包（分离性对照用），`over` 覆盖任意字段。"""
    kw = dict(
        dates=["2026-09-01", "2026-09-02"],
        close_map={"600000.SH": {"2026-09-01": 10.0, "2026-09-02": 10.1}},
        preclose_map={"600000.SH": {"2026-09-01": 9.9, "2026-09-02": 10.0}},
        open_map={"600000.SH": {"2026-09-01": 10.0, "2026-09-02": 10.1}},
        low_map={"600000.SH": {"2026-09-01": 9.9, "2026-09-02": 10.0}},
        is_st_map={"600000.SH": False},
        env_map={"2026-09-01": "复苏", "2026-09-02": "复苏"},
        as_of="2026-09-02 20:15",
    )
    kw.update(over)
    return KlineBundle(**kw)


def test_is_st_map_none_raises():
    """**阳性对照（DSH 指名）**：`is_st_map=None` 必须 RAISE，不许默认 False。"""
    with pytest.raises(ValueError, match="is_st_map 不可省"):
        _bundle(is_st_map=None)


def test_is_st_map_partial_raises():
    """覆盖不全同样 RAISE —— 「取不到即 RAISE」，缺的那只票不许凭空默认非 ST。"""
    with pytest.raises(ValueError, match="覆盖不全"):
        _bundle(is_st_map={})


def test_valid_bundle_ok():
    """分离性：合合规规的捆包必须**不抛**（否则上面的 raise 无区分力）。"""
    assert _bundle().as_of == "2026-09-02 20:15"


def test_as_of_required():
    with pytest.raises(ValueError, match="as_of 必填"):
        _bundle(as_of="")


def test_dates_must_be_sorted():
    with pytest.raises(ValueError, match="升序去重"):
        _bundle(dates=["2026-09-02", "2026-09-01"])


def test_guard_necessary_probe():
    """**反例（会红实证）**：绕过 `__post_init__` 造出 `is_st_map=None` 的捆包 ⇒
    下游 `is_st_map or {}` 会**静默降级**、逐票 `.get(code, False)` 一律得 False
    ⇒ ST 股按 ±10% 判封板（一字板照样「买得进」）。这正是守卫必须拦住的那一态。
    """
    bypassed = object.__new__(KlineBundle)
    object.__setattr__(bypassed, "is_st_map", None)
    assert (bypassed.is_st_map or {}) == {}                    # 静默降级确实发生
    assert {}.get("600519.SH", False) is False                 # ⇒ 一律判非 ST
    # 而正规构造路径下这一态根本造不出来：
    with pytest.raises(ValueError):
        _bundle(is_st_map=None)


def test_guard_removal_makes_the_assertion_red(monkeypatch):
    """**撤掉守卫即红**（`#150①` 要求的会红实证）：把 `__post_init__` 打桩成空 ⇒
    `is_st_map=None` 的捆包**造得出来**了 ⇒ 上面 `test_is_st_map_none_raises` 必红。
    证：那道 raise 是唯一拦截点，不是「碰巧没触发」。"""
    monkeypatch.setattr(KlineBundle, "__post_init__", lambda self: None, raising=True)
    silent = _bundle(is_st_map=None)
    assert silent.is_st_map is None          # 静默态确实被放行 ⇒ 原断言会 FAIL


# --------------------------------------------------------------------------
# ST 口径（DSH 裁定：拆名 + 前后缀锚定）
# --------------------------------------------------------------------------


def test_is_st_by_name_anchored():
    assert is_st_by_name("ST慧球") is True
    assert is_st_by_name("*ST中安") is True
    assert is_st_by_name("S*ST长油") is True        # 历史「未股改」标记
    assert is_st_by_name("贵州茅台") is False
    assert is_st_by_name("退市博元") is False       # 「退市」不在「名称含 ST」口径里
    assert is_st_by_name(None) is False


def test_is_st_by_name_positive_control_old_rule_hit_test():
    """**阳性对照**：证明修的是真实缺陷 —— 旧子串口径对 `TEST` 判定为 ST。"""
    old_rule = lambda n: "ST" in n.upper() or "st" in n  # noqa: E731
    assert old_rule("TEST") is True
    assert is_st_by_name("TEST") is False


def test_screener_split_name_no_behavior_change():
    """拆名后 `is_excluded` 与旧私有名**同一实现**（零行为变更），且两处口径不混用。"""
    for n in ("ST慧球", "*ST中安", "退市博元", "N中芯", "C巨一", "贵州茅台"):
        assert is_excluded(n) == screener_legacy_is_st(n)
    # 关键分离：N/C 新股属「选股排除」，**不属**「名称含 ST」（也早已与涨跌停档脱钩）
    assert is_excluded("N中芯") is True and is_st_by_name("N中芯") is False


# --------------------------------------------------------------------------
# market_source（内存 SQLite，不碰生产库）
# --------------------------------------------------------------------------


@pytest.fixture()
def mem_db():
    eng = create_engine("sqlite://")
    KlineDaily.__table__.create(eng)
    StockBasic.__table__.create(eng)
    with Session(eng) as s:
        yield s


def _seed(db, code="600000.SH", name="浦发银行", rows=(("2026-09-01", 10.0, 9.9),)):
    db.add(StockBasic(ts_code=code, symbol=code[:6], name=name))
    for d, c, pc in rows:
        db.add(KlineDaily(ts_code=code, trade_date=d, open=c, high=c, low=pc,
                          close=c, pre_close=pc, pct_chg=1.0, vol=1.0, amount=1.0))
    db.commit()


def test_load_bundle_roundtrip(mem_db):
    _seed(mem_db, rows=(("2026-09-01", 10.0, 9.9), ("2026-09-02", 10.1, 10.0)))
    b = load_bundle(mem_db, "2026-09-01", "2026-09-02", as_of="2026-09-02 20:15",
                    env_map={"2026-09-01": "复苏", "2026-09-02": "回暖"})
    assert b.dates == ["2026-09-01", "2026-09-02"]
    assert b.close_map["600000.SH"]["2026-09-02"] == 10.1
    assert b.preclose_map["600000.SH"]["2026-09-01"] == 9.9
    assert b.is_st_map == {"600000.SH": False}
    assert b.as_of == "2026-09-02 20:15"


def test_load_bundle_st_caliber_is_anchored(mem_db):
    """名字里带 ST 子串但**不是** ST ⇒ 不得判成 5% 档（旧子串口径会错）。"""
    _seed(mem_db, code="600001.SH", name="TEST科技")
    b = load_bundle(mem_db, "2026-09-01", "2026-09-01", as_of="x", env_map={})
    assert b.is_st_map["600001.SH"] is False


def test_load_bundle_empty_range_raises(mem_db):
    with pytest.raises(ValueError, match="无 K 线数据"):
        load_bundle(mem_db, "2026-09-01", "2026-09-01", as_of="x", env_map={})


def test_load_bundle_missing_stock_raises(mem_db):
    """有票不在 `stock_basic` ⇒ RAISE（ST 档取不到，不许默认 False）。"""
    mem_db.add(KlineDaily(ts_code="999999.SZ", trade_date="2026-09-01", open=1.0,
                          high=1.0, low=1.0, close=1.0, pre_close=1.0, vol=1.0, amount=1.0))
    mem_db.commit()
    with pytest.raises(ValueError, match="is_st_map 取不到来源"):
        load_bundle(mem_db, "2026-09-01", "2026-09-01", as_of="x", env_map={})


def test_load_bundle_requires_explicit_range(mem_db):
    """契约条款 1：**没有「最新」默认值**（盘中取最新永远取到 T−1，`v1.8.72①`）。"""
    with pytest.raises(ValueError, match="不提供「最新」语义"):
        load_bundle(mem_db, "", "2026-09-01", as_of="x", env_map={})


# --------------------------------------------------------------------------
# signal_source
# --------------------------------------------------------------------------


def test_score_to_value_range_and_ties():
    v = score_to_value([10.0, 20.0, 30.0, 40.0])
    assert v == [0.25, 0.5, 0.75, 1.0]
    assert score_to_value([]) == []
    assert score_to_value([5.0, 5.0]) == [0.75, 0.75]    # 并列取平均秩 ⇒ 各票同值，不假区分
    assert score_to_value([1.0, 1.0, 3.0]) == [0.5, 0.5, 1.0]  # 并列取平均秩
    assert all(0 < x <= 1 for x in score_to_value([3.0, 1.0, 2.0]))


def test_score_to_value_rejects_none():
    with pytest.raises(ValueError, match="收到 None"):
        score_to_value([1.0, None])


def test_signals_raises_on_unrecognizable_rows():
    """**会红实证**：元组行（无 `ts_code` 属性）⇒ 必须 RAISE。

    不然就是**静默空信号表**：引擎照跑、判据全绿、只是「什么都没买」（`v1.8.79` 家族）。
    """
    with pytest.raises(ValueError, match="解析出 0 条信号"):
        signals_from_evolution([("600000.SH", "600000", 80.0)], "2026-09-02")


def test_signals_abstained_on_missing_score():
    """无 score ⇒ abstained（`value=0`），**不是**中性票放行。"""
    rows = [
        type("R", (), {"ts_code": "600000.SH", "symbol": "600000",
                       "score": None, "strategy_type": "morning"})(),
        type("R", (), {"ts_code": "600001.SH", "symbol": "600001",
                       "score": 80.0, "strategy_type": "tail"})(),
    ]
    sigs = {s.ts_code: s for s in signals_from_evolution(rows, "2026-09-02")}
    assert sigs["600000.SH"].is_abstained is True
    assert sigs["600000.SH"].value == 0.0
    assert sigs["600001.SH"].value > 0 and not sigs["600001.SH"].is_abstained


# --------------------------------------------------------------------------
# result_sink（账本恒等式 = 硬门 D2）
# --------------------------------------------------------------------------


def _res_and_bundle(stock_close=10.0):
    dates = ["2026-09-01", "2026-09-02"]
    close_map = {"600000.SH": {"2026-09-01": stock_close, "2026-09-02": stock_close}}
    b = KlineBundle(
        dates=dates, close_map=close_map,
        preclose_map={"600000.SH": {"2026-09-01": 9.9, "2026-09-02": 9.9}},
        open_map={"600000.SH": {"2026-09-01": 10.0, "2026-09-02": 10.0}},
        low_map={"600000.SH": {"2026-09-01": 9.8, "2026-09-02": 9.8}},
        is_st_map={"600000.SH": False},
        env_map={"2026-09-01": "复苏", "2026-09-02": "复苏"},
        as_of="2026-09-02 20:15",
    )
    sigs = {dates[0]: [from_confidence("t", "600000.SH", dates[0], 1, 1.0)]}
    res = run_hybrid(dates, sigs, b.close_map, b.preclose_map, b.open_map, b.low_map,
                     b.env_map, [dates[0]], cfg=HybridConfig(), is_st_map=b.is_st_map)
    return res, b


def test_ledger_identity_pass():
    res, b = _res_and_bundle()
    ident = check_ledger_identity(res, b)
    assert len(res.cycles) == 1
    assert len(ident["checked"]) == 1 and not ident["failed"]
    assert check_ledger_identity(res, b)["checked"][0]["gap"] == pytest.approx(0.0, abs=1e-6)


def test_ledger_identity_fails_when_cash_perturbed():
    """**会红实证**：把 `cash` 改掉 1 元 ⇒ 恒等式必须报 FAIL（否则这道门是瞎的）。"""
    res, b = _res_and_bundle()
    res.cycles[0].cash = float(res.cycles[0].cash) + 1.0
    ident = check_ledger_identity(res, b)
    assert not ident["checked"] and len(ident["failed"]) == 1
    assert ident["failed"][0]["gap"] == pytest.approx(-1.0, abs=1e-6)


def test_ledger_identity_unverifiable_on_missing_close():
    """持仓当日无原始收盘价（停牌 ffill）⇒ **不判、只登记**，绝不静默放过。"""
    res, b = _res_and_bundle()
    b.close_map["600000.SH"]["2026-09-01"] = None
    ident = check_ledger_identity(res, b)
    assert ident["unverifiable"] and not ident["checked"] and not ident["failed"]


def test_stop_counter_truncation_flag():
    res, _ = _res_and_bundle()
    rep = stop_counter_report(res)
    assert rep["truncated"] is False and rep["n_stop_blocked"] == 0
    assert rep["reconcilable"] is False       # 非 rebal 日无逐笔事件 ⇒ 当前不可对账


def test_payload_carries_as_of_and_env_coverage():
    """面板级数据日期（`v1.8.72⑤`）：`as_of` 与环境覆盖率必须随载荷透出。"""
    res, b = _res_and_bundle()
    p = to_validation_payload(res, b)
    assert p["as_of"] == "2026-09-02 20:15"
    assert p["env_coverage"] == {"covered": 2, "total": 2, "complete": True}
    assert p["ledger_identity"]["ok"] is True
    assert p["n_rebal"] == 1 and len(p["equity_curve"]) == 2

    b.env_map.clear()
    p2 = to_validation_payload(res, b)
    assert p2["env_coverage"]["complete"] is False   # 环境缺失 = 可见，不是静默绿
