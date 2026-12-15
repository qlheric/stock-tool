"""真样本外切分（purged + embargo）单测 —— 派单 `20260926-2315` §二.3。

**硬判据**：两处自检都要能红（脏输入必须判红），另给绿屏（干净输入通过）。
只绿不红 = 判据无效 ⇒ 红屏用例与绿屏用例**同等重要**，改判据时不许只留绿的。

除「能红」外，另钉三条容易被静默改坏的：
  ① `H` **随线取值**（短线 1 / 波段 5 / 长线 5），不是全局常量；
  ② 开关**默认关**（`E3_TRUE_OOS_SPLIT` 未设 ⇒ `False`）；
  ③ 单折尾部切分下 `embargo` 段**结构上恒空** —— 这是事实，不是 bug（写死防误改）。
"""
from __future__ import annotations

import pytest

from app.services.oos_split import (
    ENV_FLAG,
    check_split,
    embargo_violations,
    horizon_bars,
    purge_violations,
    purged_embargo_split,
    true_oos_split_enabled,
)

DATES = ["2026-08-%02d" % d for d in range(1, 21)]      # 20 个交易日（示意）


# ── 开关 ────────────────────────────────────────────────────────────────────
def test_flag_default_off(monkeypatch):
    """未设环境变量 ⇒ 默认关（不激活不得改进化结果）。"""
    monkeypatch.delenv(ENV_FLAG, raising=False)
    assert true_oos_split_enabled() is False


@pytest.mark.parametrize("val", ["1", "true", "TRUE", "on", " yes "])
def test_flag_on(monkeypatch, val):
    monkeypatch.setenv(ENV_FLAG, val)
    assert true_oos_split_enabled() is True


@pytest.mark.parametrize("val", ["0", "false", "off", ""])
def test_flag_off_values(monkeypatch, val):
    monkeypatch.setenv(ENV_FLAG, val)
    assert true_oos_split_enabled() is False


# ── H 随线取值 ───────────────────────────────────────────────────────────────
def test_horizon_bars_per_line():
    """H 由 `eval_window().eval_field` 反解 ⇒ 短线 1 / 波段 5 / 长线 5。"""
    assert horizon_bars("screener_oversold_bounce") == 1     # short  ⇒ pct_1d
    assert horizon_bars("screener_pullback") == 5            # mid    ⇒ pct_5d
    assert horizon_bars("screener_value_pick") == 5          # long   ⇒ pct_5d


def test_purge_count_follows_h():
    """同一切分比下，H 越大被 purge 的边界样本越多 —— 证明 H 真的随线在动。"""
    short = purged_embargo_split(DATES, "screener_oversold_bounce")   # H=1
    mid = purged_embargo_split(DATES, "screener_pullback")            # H=5
    assert len(short["test"]) == len(mid["test"]) == 6                # 测试段同规则
    assert len(mid["purged"]) > len(short["purged"])
    assert len(mid["train"]) < len(short["train"])


# ── 绿屏 ────────────────────────────────────────────────────────────────────
def test_clean_split_is_green():
    """干净切分：purge/embargo 全部门禁为零违规。"""
    sp = purged_embargo_split(DATES, "screener_oversold_bounce")
    assert check_split(DATES, sp) == []
    assert len(sp["train"]) == 13 and len(sp["test"]) == 6 and len(sp["purged"]) == 1
    assert set(sp["train"]).isdisjoint(sp["test"])                    # 训练/测试不相交
    assert sp["train"] + sp["purged"] + sp["test"] == DATES           # 三段并集 == 原序列，不丢样本


def test_empty_dates_is_empty_not_crash():
    sp = purged_embargo_split([], "screener_pullback")
    assert sp["train"] == [] and sp["test"] == [] and sp["purged"] == []


def test_tail_split_embargo_is_structurally_empty():
    """单折尾部切分下测试段之后再无样本 ⇒ embargo 段恒空（事实，防被误当 bug 改掉）。"""
    sp = purged_embargo_split(DATES, "screener_pullback")
    assert sp["embargoed"] == []
    assert embargo_violations(sp["train"], sp["test"], sp["h"], sp["embargo_h"], DATES) == []


# ── 必红①：purge ────────────────────────────────────────────────────────────
def test_purge_leak_must_go_red():
    """把「标签窗口伸进测试段」的样本塞回训练 ⇒ 必须判红（否则判据无效）。"""
    sp = purged_embargo_split(DATES, "screener_oversold_bounce")
    dirty = sp["train"] + sp["purged"]
    v = purge_violations(dirty, sp["test"], sp["h"], DATES)
    assert v, "purge 脏输入未判红 ⇒ 判据无效"
    assert any(sp["purged"][0] in x for x in v)
    # 干净训练段必须仍是绿的（阳性/阴性同框）
    assert purge_violations(sp["train"], sp["test"], sp["h"], DATES) == []


# ── 必红②：embargo ──────────────────────────────────────────────────────────
def test_embargo_leak_must_go_red():
    """多折形状：测试段在中间、训练段混进「测试段之后 embargo 窗内」样本 ⇒ 必须判红。"""
    mid_test = DATES[8:14]                       # 位置 8..13
    dirty = DATES[:6] + DATES[14:]               # 训练段含测试段之后的样本
    v = embargo_violations(dirty, mid_test, 1, 1, DATES)
    assert v, "embargo 脏输入未判红 ⇒ 判据无效"
    # 剔除 embargo 窗内那根之后必须转绿
    clean = [d for d in dirty if d != DATES[14]]
    assert embargo_violations(clean, mid_test, 1, 1, DATES) == []


def test_position_unknown_is_flagged_not_ignored():
    """训练样本不在全序里 ⇒ 判违规（宁严勿松），不得静默放过。"""
    sp = purged_embargo_split(DATES, "screener_oversold_bounce")
    v = purge_violations(sp["train"] + ["1999-01-01"], sp["test"], sp["h"], DATES)
    assert any("不在 all_dates" in x for x in v)


# ── 接线：默认关必须与原行为**同对象** ──────────────────────────────────────
def test_wiring_default_off_is_identity(monkeypatch):
    """关闭态 `_oos_split_for` 必须把入参**原对象**返回 ⇒ 搜索／台账读到的东西一个字节都没变。"""
    from app.services.strategy_evolve_params import _oos_split_for

    monkeypatch.delenv(ENV_FLAG, raising=False)
    d, ho = list(DATES), ["x"]
    sd, oh = _oos_split_for(d, "screener_pullback", ho)
    assert sd is d and oh is ho


def test_wiring_on_splits_train_and_test(monkeypatch):
    """开启态：搜索拿到训练段、台账拿到测试段，且两段无交集。"""
    from app.services.strategy_evolve_params import _oos_split_for

    monkeypatch.setenv(ENV_FLAG, "1")
    sd, oh = _oos_split_for(list(DATES), "screener_oversold_bounce", ["ignored"])
    assert set(sd).isdisjoint(oh)
    assert len(sd) == 13 and len(oh) == 6
    assert oh == DATES[-6:]                      # 测试段 == 窗口尾部，与评估口径同源


def test_ledger_caliber_follows_flag(monkeypatch):
    """口径随数落盘：关 ⇒ 「非真样本外」；开 ⇒ 真样本外声明。两者必须不同。"""
    from app.services.evolution_trial_ledger import OOS_CALIBER, TRUE_OOS_CALIBER

    assert OOS_CALIBER != TRUE_OOS_CALIBER
    assert "不是真样本外" in OOS_CALIBER       # 关闭态必须自带「不得作验收依据」语义
    assert "真样本外" in TRUE_OOS_CALIBER and "不得作验收依据" not in TRUE_OOS_CALIBER

def test_flag_settings_fallback(monkeypatch):
    """2026-12-16 收口：env 未设时回退 settings.e3_true_oos_split。"""
    from app.core.config import settings
    monkeypatch.delenv(ENV_FLAG, raising=False)
    monkeypatch.setattr(settings, "e3_true_oos_split", True)
    assert true_oos_split_enabled() is True
    monkeypatch.setattr(settings, "e3_true_oos_split", False)
    assert true_oos_split_enabled() is False


def test_env_overrides_settings(monkeypatch):
    """env 存在时以 env 为准（watchdog 注入 1 / 显式 0 都压过 settings）。"""
    from app.core.config import settings
    monkeypatch.setattr(settings, "e3_true_oos_split", True)
    monkeypatch.setenv(ENV_FLAG, "0")
    assert true_oos_split_enabled() is False
