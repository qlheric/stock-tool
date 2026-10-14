# -*- coding: utf-8 -*-
"""减法专项 · 真源合并自检（2026-09-13 DSH）

用途：证明「同一策略的周期只有一个答案了」。改前实测两处副本分叉（`cbw_relpool_replay` 7/20、
`tomorrow_watch_service` 的 momentum_strong 自报 short vs 真源 short_mid）。
改后本脚本应当**全绿**：任何一处再分叉都会红。

只读、无副作用。用法：`python scripts/dsh_horizon_single_source_check.py`
"""
from __future__ import annotations

import os
import sys

BACKEND = r"G:\workagent1\stock-tool\backend"
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
SCRIPTS = os.path.join(BACKEND, "scripts")

from app.services.trading_style import STRATEGY_HORIZON, horizon_of  # noqa: E402

FAILS: list[str] = []
OKS: list[str] = []


def check(cond: bool, label: str) -> None:
    (OKS if cond else FAILS).append(label)


print("=" * 78)
print("减法专项 · 周期口径单一真源自检")
print("=" * 78)

# ── 1. 真源自洽：真源键必须原样映射 ────────────────────────────────
print("\n[1] 真源键原样映射（20 条）")
for k, v in STRATEGY_HORIZON.items():
    got = horizon_of(k)
    check(got == v, f"horizon_of({k!r}) == {v!r}（实得 {got!r}）")
print(f"    {len(STRATEGY_HORIZON)} 条全部原样命中 ✓" if not FAILS else f"    失败 {len(FAILS)} 条")

# ── 2. ★核心：裸名归一（本次修复的目标） ──────────────────────────
print("\n[2] ★ 裸名归一（watch_pick.source 存的裸名）")
BARE = ["momentum_limit", "momentum_strong", "trend_breakout", "trend_pullback",
        "trend_follow", "reversal_bottom", "reversal_oversold"]
for b in BARE:
    want = STRATEGY_HORIZON[f"watch_{b}"]
    got = horizon_of(b)
    check(got == want, f"horizon_of({b!r}) → {got!r}（真源 watch_{b} = {want!r}）")
    print(f"    {b:20s} → {got:10s} (真源 {want})")

# ── 3. 未注册名仍回退 mid（不得误判为新策略） ──────────────────────
print("\n[3] 未注册名回退 mid（含 screener_custom）")
for u in ["screener_custom", "morning_dim:xxx", "", "不存在的策略"]:
    got = horizon_of(u)
    check(got == "mid", f"未注册 {u!r} → mid（实得 {got!r}）")
    print(f"    {u!r:24s} → {got!r}")

# ── 4. 脚本副本已收归一：cbw_relpool_replay 与真源逐键比对 ──────────
print("\n[4] cbw_relpool_replay.horizon_of 与真源逐键比对（改前 7/20 分叉）")
sys.path.insert(0, SCRIPTS)
try:
    import cbw_relpool_replay as rp  # noqa: E402
    diverge = []
    for k, v in STRATEGY_HORIZON.items():
        got = rp.horizon_of(k)
        if got != v:
            diverge.append((k, v, got))
    check(not diverge, f"副本分叉 = {len(diverge)}/20（应为 0）")
    for k, v, got in diverge:
        print(f"    ✗ {k}: 真源 {v} vs 副本 {got}")
    print(f"    分叉 {len(diverge)}/20" + (" ✓" if not diverge else " ✗"))
    # 维度前缀仍要能归一
    for dim, want in (("morning_dim:x", "short"), ("tail_dim:x", "short_mid")):
        got = rp.horizon_of(dim)
        check(got == want, f"副本 {dim} → {got!r}（应 {want!r}）")
        print(f"    {dim!r:18s} → {got!r} (应 {want!r})")
except Exception as exc:  # noqa: BLE001
    check(False, f"导入 cbw_relpool_replay 失败: {exc}")
    print(f"    !! 导入失败：{exc}")

# ── 5. 落库侧不再硬编码：tomorrow_watch_service._watch_horizon ──────
print("\n[5] tomorrow_watch_service._watch_horizon 与真源逐键比对")
try:
    from app.services.tomorrow_watch_service import _watch_horizon  # noqa: E402
    for b in BARE:
        want = STRATEGY_HORIZON[f"watch_{b}"]
        got = _watch_horizon(b)
        check(got == want, f"_watch_horizon({b!r}) → {got!r}（应 {want!r}）")
    print("    7/7 " + ("一致 ✓" if all(_watch_horizon(b) == STRATEGY_HORIZON[f'watch_{b}'] for b in BARE) else "不一致 ✗"))
    print(f"    ★ momentum_strong 现为 {_watch_horizon('momentum_strong')!r}"
          f"（改前硬编码 'short'，真源 {STRATEGY_HORIZON['watch_momentum_strong']!r}）")
except Exception as exc:  # noqa: BLE001
    check(False, f"导入 _watch_horizon 失败: {exc}")
    print(f"    !! 导入失败：{exc}")

# ── 汇总 ──────────────────────────────────────────────────────────
print("\n" + "=" * 78)
if FAILS:
    print(f"❌ 失败 {len(FAILS)} 项：")
    for f in FAILS:
        print(f"   - {f}")
    sys.exit(1)
print(f"✅ 全绿：{len(OKS)} 项检查通过 —— 周期口径已是单一真源")
sys.exit(0)
