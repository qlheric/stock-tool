# -*- coding: utf-8 -*-
"""防泄漏断言：**特征装配 / 取数入口**必须保证「特征 ∩ `fwd*` == ∅」（派单 `20260926-2220` §一.B）。

**治的病**：`factor_snapshot` 的键集含 `fwd1/fwd3/fwd5/fwd20` 四个**前向收益标签**
（它们落库只为让下游一次读全），任何把整份键集当特征喂进模型的地方
＝ 把未来收益当因子（前视偏差），而且**跑起来毫无症状**。

**口径唯一来源**：`replay_shadow_write.FACTOR_ONLY_COLS`（15 维纯因子）。
本模块**不另造白名单** —— 白名单的第二份副本就是下一处泄漏的入口。

用法（在取数入口调用一行）：
    from pit_leakage_guard import guard_features
    feats = guard_features(df.columns, where='_load_replay:%s' % batch)

自检：
    backend\\.venv\\Scripts\\python.exe scripts\\pit_leakage_guard.py --selftest
"""
from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from replay_shadow_write import FACTOR_ONLY_COLS  # noqa: E402  ← 口径唯一来源

# `factor_snapshot` 展开后除因子/标签外的**标识列**（由取数侧注入，非因子）
ID_COLS = ("trade_date", "ts_code")

LABEL_PREFIX = "fwd"


class FactorLeakageError(AssertionError):
    """特征面混入标签列（或出现未经口径确认的新列）—— 显式报错，禁静默放过。"""


def label_cols(cols) -> list[str]:
    """键集里的前向收益标签（判据 = 前缀，与 `FACTOR_ONLY_COLS` 的派生规则**同一处口径**）。"""
    return [c for c in cols if str(c).startswith(LABEL_PREFIX)]


def feature_cols_of(cols) -> list[str]:
    """从键集里取**特征面** = 去掉标识列与标签列。"""
    return [c for c in cols if c not in ID_COLS and not str(c).startswith(LABEL_PREFIX)]


def check_features(features, expected_only=None) -> list[str]:
    """纯函数：返回违规说明列表（空 = 通过）。`expected_only` 缺省 = `FACTOR_ONLY_COLS`。

    ⚠ **传入的 `features` 即「特征面」本身** —— 本函数**不会**替你剥掉 `fwd*`
    （见下方 `guard_frame` 的说明：先剥再判会让整条断言恒真 ＝ 假绿）。

    ① **特征 ∩ `fwd*` == ∅**（派单原文的硬判据）；
    ② 特征必须是 `FACTOR_ONLY_COLS` 的**子集** —— 新加的列没进过口径 ⇒ 红（防「悄悄多一列」）；
    ③ fail-closed：`FACTOR_ONLY_COLS` 自身若含标签 ⇒ 口径源已坏，红（否则本闸门失去观测面）。
    """
    allowed = list(FACTOR_ONLY_COLS if expected_only is None else expected_only)
    bad: list[str] = []

    src_leak = label_cols(allowed)
    if src_leak:
        return ["口径源 FACTOR_ONLY_COLS 自身含标签列 %s ⇒ 闸门失去观测面（fail-closed）" % src_leak]

    leaked = label_cols(features)
    if leaked:
        bad.append("特征面混入前向收益标签 %s —— 等于把未来收益当因子（前视偏差）" % leaked)

    extra = [c for c in features if c not in allowed]
    if extra:
        bad.append("特征面含 FACTOR_ONLY_COLS 之外的列 %s ⇒ 新列未经口径确认，禁直接当特征用" % extra)
    return bad


def _raise(where: str, problems: list[str]):
    raise FactorLeakageError(
        "[防泄漏断言] %s 未通过 %d 项：\n   - %s\n   （口径源 = replay_shadow_write.FACTOR_ONLY_COLS）"
        % (where, len(problems), "\n   - ".join(problems)))


def guard_feature_list(features, where: str, expected_only=None) -> list[str]:
    """**特征装配入口**用：`features` **就是**你要喂进模型的那一份 ⇒ 原位判，违规即抛。

    这是派单原文那条判据的字面实现 —— 若调用方给进来的列表里带 `fwd5`，这里必红。
    """
    problems = check_features(list(features), expected_only)
    if problems:
        _raise(where, problems)
    return list(features)


def guard_frame(cols, where: str, expected_only=None) -> list[str]:
    """**取数入口**用：传**原始帧的列**，由本函数派生特征面（剥标识列 ＋ 标签列）后再判。

    ⚠ 两者**不能合并**：若只有一个「先剥再判」的入口，那么拿一个带 `fwd5` 的列表喂进去
    会被剥掉、永远判绿 —— 断言恒真（本仓反复登记的「判据自己会骗人」形状）。
    故「不剥就判」与「剥了再判」必须是**两个具名入口**，各自被自检的阳性对照覆盖。
    """
    return guard_feature_list(feature_cols_of(cols), where, expected_only)


# ─────────────────────────────── 自检（红/绿两屏） ───────────────────────────────
def selftest() -> int:
    bad: list[str] = []

    # 绿屏：真实键集（15 因子 + 4 标签 + 2 标识）⇒ guard_frame 派生特征面后必须通过
    real = ["trade_date", "ts_code"] + list(FACTOR_ONLY_COLS) + ["fwd1", "fwd3", "fwd5", "fwd20"]
    try:
        feats = guard_frame(real, where="selftest:绿屏")
        if len(feats) != 15:
            bad.append("绿屏：特征面应为 15 列，实为 %d" % len(feats))
        print("[绿屏] 真键集 %d 列 ⇒ 特征面 %d 列，无标签、无越界列 ✅" % (len(real), len(feats)))
    except FactorLeakageError as exc:
        bad.append("绿屏被误判：%s" % exc)

    # 红屏 ①：把 fwd5 当特征送进 **特征装配入口** ⇒ 必须红（这条若绿 = 断言恒真）
    try:
        guard_feature_list(list(FACTOR_ONLY_COLS) + ["fwd5"], where="selftest:红屏①")
        bad.append("红屏①失败：fwd5 当特征竟未拦住（断言恒真 = 假绿）")
    except FactorLeakageError as exc:
        print("[红屏①] fwd5 当特征送出 ⇒ FactorLeakageError ✅（能红）\n        %s"
              % str(exc).splitlines()[1].strip())

    # 红屏 ②：出现 FACTOR_ONLY_COLS 之外的新列 ⇒ 也必须红（防悄悄多一列）
    try:
        guard_feature_list(list(FACTOR_ONLY_COLS) + ["ret_fwd_5"], where="selftest:红屏②")
        bad.append("红屏②失败：口径外新列竟未拦住")
    except FactorLeakageError as exc:
        print("[红屏②] 塞入口径外新列 ⇒ FactorLeakageError ✅（能红）\n        %s"
              % str(exc).splitlines()[1].strip())

    # 红屏 ④：**取数入口**（guard_frame）也必须能红 —— 塞一个口径外新列进原始帧
    try:
        guard_frame(real + ["ret_fwd_5"], where="selftest:红屏④")
        bad.append("红屏④失败：原始帧多出口径外列竟未拦住")
    except FactorLeakageError:
        print("[红屏④] 原始帧多出口径外列 ⇒ FactorLeakageError ✅（取数入口也真会红）")

    # 红屏 ③（fail-closed）：口径源自身被污染 ⇒ 必须红，而不是恒绿
    if not check_features(["turn20"], expected_only=["turn20", "fwd5"]):
        bad.append("红屏③失败：口径源含标签时竟判通过（闸门会恒绿）")
    else:
        print("[红屏③] 口径源自身含标签 ⇒ 判红（fail-closed）✅")

    if bad:
        print("[防泄漏守卫] ❌ 未通过 %d 项：" % len(bad))
        for b in bad:
            print("   -", b)
        return 1
    print("[防泄漏守卫] ✅ 全过：绿屏 1 组 ／ 红屏 3 组（含 fail-closed）")
    return 0


if __name__ == "__main__":
    sys.exit(selftest())
