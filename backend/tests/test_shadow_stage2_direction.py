"""影子通道 阶 2 单测（**双向对照**：阳性面 + 阴性面都要有 —— 只证阳性面的门不算证过）。

被测对象 = `scripts/claude_shadow_stage2_direction.py`（派单 `20260924-1100` 阶 2）。
覆盖四类：

  A. **钳死值契约**：写死值放行；`0.08` / `0.0` / `-0.99` / 越界 / 非数字 **必须 RAISE**
     （这两个陷阱值的可怕之处是「不抛异常、只表现为行为异常」⇒ 只能靠契约拦）。
  B. **归因干净**：三臂必须共用**同一个** `cfg` 与**同一份** maps（对象同一性），
     且三臂信号**互不相同** —— 否则「只让方向输入这一个轴变」这句话不成立。
  C. **零静默降级**：非空输入 ⇒ 非空输出；缺臂 ⇒ RAISE（不许悄悄少一条臂）。
  D. **引擎确定性（阳性 + 阴性对照）**：同信号 ⇒ 逐位相同净值；不同信号 ⇒ 净值不同。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
# 2026-11-28 整理：被测脚本 `claude_shadow_stage2_direction.py` 已被归档到
# `scripts/archive/`（原 backend/scripts 下已不存在）⇒ 补一条归档路径，让测试继续有效，
# 而不是删测试或跳过（跳过等于放弃覆盖）。若将来脚本恢复到位，删掉这一条即可。
for _p in (str(_BACKEND), str(_BACKEND / "scripts"), str(_BACKEND.parent / "scripts" / "archive")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.quant.hybrid import HybridConfig, run_hybrid  # noqa: E402
from app.quant.signal import from_confidence  # noqa: E402
from claude_shadow_stage2_direction import (  # noqa: E402
    ARMS,
    PINNED_STOP_PCT,
    crosscheck_picks,
    resolve_pinned_stop,
    run_arms,
    signals_for_arm,
    topn_picks,
)


# ============================== 夹具 ==============================


def _fake_bundle(n_days: int = 12, codes=("000001.SZ", "600000.SH")):
    """最小合成捆包：代码 0 每日 +2%，代码 1 每日 -2%（走势可分 ⇒ 选谁看得出来）。"""
    dates = [f"2026-01-{i + 1:02d}" for i in range(n_days)]
    close, pre, op, low = {}, {}, {}, {}
    for k, code in enumerate(codes):
        drift = 1.02 if k == 0 else 0.98
        close[code], pre[code], op[code], low[code] = {}, {}, {}, {}
        px = 10.0
        for d in dates:
            prev = px
            px = px * drift
            close[code][d] = round(px, 4)
            pre[code][d] = round(prev, 4)
            op[code][d] = round((px + prev) / 2, 4)
            low[code][d] = round(min(px, prev) * 0.995, 4)
    return SimpleNamespace(
        dates=dates, close_map=close, preclose_map=pre, open_map=op, low_map=low,
        is_st_map={c: False for c in codes}, env_map={d: "复苏" for d in dates},
        as_of="2026-01-12 20:10",
    )


# ============================== A. 钳死值契约 ==============================


def test_pinned_stop_written_value_passes():
    assert resolve_pinned_stop(PINNED_STOP_PCT) == PINNED_STOP_PCT == -0.05


@pytest.mark.parametrize("bad", [0.08, 0.0, -0.99, -1.0, 0.5, -0.06, 1])
def test_pinned_stop_forbidden_or_out_of_range_raises(bad):
    """阴性面：禁止值 / 越界值 / 与写死值不等 ⇒ 一律 RAISE（禁静默透传）。"""
    with pytest.raises(ValueError):
        resolve_pinned_stop(bad)


@pytest.mark.parametrize("bad", [True, "x", None, [0.05]])
def test_pinned_stop_non_numeric_raises(bad):
    """`bool` 是 `int` 子类 ⇒ 必须单独排除，否则 `False`/`True` 会被当 0.0/1.0 混过去。"""
    with pytest.raises(TypeError):
        resolve_pinned_stop(bad)


def test_hybrid_config_has_same_contract_at_engine_layer():
    """引擎层的同一契约（本单不新增，只确认影子脚本踩不上它）——阳性 + 阴性各一。"""
    assert HybridConfig(stop_pct=-0.05).stop_pct == -0.05
    with pytest.raises(ValueError):
        HybridConfig(stop_pct=0.08)
    with pytest.raises(ValueError):
        HybridConfig(stop_pct=0.0)


# ============================== B. 归因干净 ==============================


def test_run_arms_shares_one_cfg_and_same_maps():
    """三臂必须共用**同一个 cfg 对象**与**同一份 maps**（否则净值差不可归因）。"""
    bundle = _fake_bundle()
    seen = []

    def fake_runner(dates, signals, close_map, preclose_map, open_map, low_map,
                    env_map, rebal_dates, *, cfg, is_st_map):
        seen.append({"cfg_id": id(cfg), "close_id": id(close_map), "low_id": id(low_map),
                     "sigs": tuple(sorted(s.ts_code for s in rebal_dates_signals(signals)))})
        return SimpleNamespace(equity_curve=[1.0], cycles=[], n_gate_skip=0, n_stop=0,
                               n_stop_blocked=0, stop_errors=[], n_rebal=1)

    def rebal_dates_signals(signals):
        out = []
        for v in signals.values():
            out.extend(v)
        return out

    cfg = HybridConfig(stop_pct=PINNED_STOP_PCT, gate="off")
    d = bundle.dates[0]
    signals_by_arm = {
        "lowturn": {d: [from_confidence("lowturn", "000001.SZ", d, direction=1, confidence=1.0)]},
        "reversal": {d: [from_confidence("reversal", "600000.SH", d, direction=1, confidence=1.0)]},
        "combo": {d: [from_confidence("combo", "000001.SZ", d, direction=1, confidence=0.5),
                      from_confidence("combo", "600000.SH", d, direction=1, confidence=1.0)]},
    }
    run_arms(bundle, signals_by_arm, cfg, [d], runner=fake_runner)

    assert len(seen) == len(ARMS) == 3
    assert len({s["cfg_id"] for s in seen}) == 1, "三臂用了不同的 cfg 对象 ⇒ 归因不干净"
    assert len({s["close_id"] for s in seen}) == 1, "三臂用了不同的 close_map 对象"
    assert len({s["low_id"] for s in seen}) == 1, "三臂用了不同的 low_map 对象"
    assert len({s["sigs"] for s in seen}) == 3, "三臂信号完全相同 ⇒ 「只让一个轴变」退化成没变"


def test_run_arms_missing_arm_raises():
    """阴性面：缺一条臂 ⇒ RAISE（不许悄悄按两条臂对照）。"""
    bundle = _fake_bundle()
    cfg = HybridConfig(stop_pct=PINNED_STOP_PCT, gate="off")
    with pytest.raises(KeyError):
        run_arms(bundle, {"lowturn": {}}, cfg, [bundle.dates[0]])


# ============================== C. 零静默降级 ==============================


def test_signals_for_arm_nonempty_in_nonempty_out():
    """阳性面：非空选股 ⇒ 非空信号；且条数逐期对得上；置信度落在 (0, 1]。"""
    picks = {"d1": ["000001.SZ", "600000.SH"], "d2": ["000001.SZ"]}
    scores = {"d1": {"000001.SZ": 2.0, "600000.SH": 1.0}, "d2": {"000001.SZ": 0.5}}
    out = signals_for_arm("combo", picks, scores)
    assert {d: len(v) for d, v in out.items()} == {"d1": 2, "d2": 1}
    for sigs in out.values():
        for s in sigs:
            assert s.ts_code and s.date
            assert 0.0 < float(s.value) <= 1.0
            assert not (s.metadata or {}).get("abstained"), "有 score 就不该 abstained"


def test_signals_for_arm_empty_picks_is_empty_not_raise():
    """阴性面：**真**空输入 ⇒ 空输出（不抛）—— 与「非空输入却解析出 0 条」是两回事。"""
    assert signals_for_arm("combo", {}, {}) == {}


def test_signals_for_arm_never_silently_drops_rows():
    """🔴 本单最贵那条（`v1.8.79`）：非空输入**绝不允许**返回空信号表。"""
    picks = {"d1": ["000001.SZ"]}
    scores = {"d1": {"000001.SZ": 3.0}}
    out = signals_for_arm("lowturn", picks, scores)
    assert sum(len(v) for v in out.values()) == 1, "非空输入 ⇒ 非空输出"


# ============================== 打分 / 交叉核对 ==============================


def test_topn_picks_takes_highest_scores():
    scores = {"a": 1.0, "b": 3.0, "c": 2.0}
    assert topn_picks(scores, topn=2) == ["b", "c"]


def test_crosscheck_picks_pass_and_mismatch_raises():
    """阳性：集合一致 ⇒ 返回空清单；阴性：少一只 ⇒ RAISE（口径已漂移）。"""
    scores = {a: {"d1": {"a": 2.0, "b": 1.0}} for a in ARMS}
    scan_ok = {a: {"d1": ["b", "a"]} for a in ARMS}
    assert crosscheck_picks(scores, scan_ok) == []

    scan_bad = {a: {"d1": ["a"]} for a in ARMS}
    with pytest.raises(AssertionError):
        crosscheck_picks(scores, scan_bad)


# ============================== D. 引擎确定性（阳性 + 阴性对照） ==============================


def _run(bundle, codes, cfg, rebal_dates):
    d = rebal_dates[0]
    signals = {d: [from_confidence("t", c, d, direction=1, confidence=1.0) for c in codes]}
    return run_hybrid(bundle.dates, signals, bundle.close_map, bundle.preclose_map,
                      bundle.open_map, bundle.low_map, bundle.env_map, rebal_dates,
                      cfg=cfg, is_st_map=bundle.is_st_map)


def test_engine_same_signals_same_equity():
    """阳性对照：同信号 ⇒ 逐位相同净值（先把引擎的确定性钉住，再谈差异归因）。"""
    bundle = _fake_bundle()
    cfg = HybridConfig(stop_pct=PINNED_STOP_PCT, gate="off")
    rebal = [bundle.dates[0]]
    a = _run(bundle, ["000001.SZ"], cfg, rebal)
    b = _run(bundle, ["000001.SZ"], cfg, rebal)
    assert a.equity_curve == b.equity_curve


def test_engine_different_signals_different_equity():
    """阴性对照：换方向输入 ⇒ 净值必须不同（否则该影子设计量不出任何东西）。"""
    bundle = _fake_bundle()
    cfg = HybridConfig(stop_pct=PINNED_STOP_PCT, gate="off")
    rebal = [bundle.dates[0]]
    up = _run(bundle, ["000001.SZ"], cfg, rebal)     # 每日 +2%
    down = _run(bundle, ["600000.SH"], cfg, rebal)   # 每日 -2%
    assert up.equity_curve != down.equity_curve
    assert up.equity_curve[-1] > down.equity_curve[-1]
