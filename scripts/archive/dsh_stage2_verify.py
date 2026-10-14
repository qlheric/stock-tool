# -*- coding: utf-8 -*-
"""stage2 验收：独立复核四产物指纹 + 22 例单测 + 从逐日 CSV 复算头条读数。

不引用 Claude/代验通道的数字。判据面：单 §五 五条硬约束 + §六 六硬门。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

DRAFTS = Path(r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts")
BACKEND = Path(r"G:\workagent1\stock-tool\backend")
PY = str(BACKEND / ".venv" / "Scripts" / "python.exe")
log = lambda m: print(m, flush=True)  # noqa: E731
FAILS: list[str] = []


def ck(desc, cond, detail=""):
    log(f"  {'✅' if cond else '❌'} {desc}" + (f"  ← {detail}" if detail else ""))
    if not cond:
        FAILS.append(desc)
    return cond


ART = {
    "2026-09-25-影子通道阶2-逐日对照-2025-06-01_2026-09-24.csv":
        (17086, "5c549a49f8f3b5dd"),
    "2026-09-25-影子通道阶2-调仓期明细-2025-06-01_2026-09-24.csv":
        (4435, "1cb04eaa4f1b70e1"),
    "2026-09-25-影子通道阶2-产物-2025-06-01_2026-09-24.json":
        (78202, "7f911bd0ac0e2287"),
    "2026-09-25-影子通道阶2-摘要-2025-06-01_2026-09-24.txt":
        (1716, "d596b4b763cab9e3"),
}

log("=" * 74)
log("① 四产物指纹（自算 md5，不引用自报）")
log("=" * 74)
for name, (sz, md5_16) in ART.items():
    p = DRAFTS / name
    if not p.exists():
        ck(f"{name} 在盘", False, "缺失")
        continue
    b = p.read_bytes()
    got = hashlib.md5(b).hexdigest()[:16]
    ck(f"{name[:46]} {len(b)}B", len(b) == sz and got == md5_16, f"md5={got} 自报={md5_16}")

log("")
log("=" * 74)
log("② 22 例双向单测（亲跑）")
log("=" * 74)
r = subprocess.run([PY, "-X", "utf8", "-m", "pytest",
                    "tests/test_shadow_stage2_direction.py", "-q", "-p", "no:cacheprovider"],
                   cwd=str(BACKEND), capture_output=True, text=True, encoding="utf-8", errors="replace")
tail = [l for l in (r.stdout or "").splitlines() if "passed" in l or "failed" in l]
ck("22 例通过", r.returncode == 0 and "22 passed" in (r.stdout or ""),
   (tail or ["-"])[-1][:80])

log("")
log("=" * 74)
log("③ 从逐日对照 CSV 复算头条读数（自算）")
log("=" * 74)
csvp = DRAFTS / "2026-09-25-影子通道阶2-逐日对照-2025-06-01_2026-09-24.csv"
rows = list(csv.DictReader(io.open(csvp, encoding="utf-8-sig")))
log(f"   CSV 数据行 = {len(rows)}；列 = {list(rows[0].keys())}")

# 找三臂列名
cols = list(rows[0].keys())
arm_cols = {}
for c in cols:
    lc = c.lower()
    if any(k in lc for k in ("lowturn", "low")):
        arm_cols.setdefault("lowturn", c)
    if "reversal" in lc or "rev" in lc:
        arm_cols.setdefault("reversal", c)
    if "combo" in lc:
        arm_cols.setdefault("combo", c)
log(f"   识别到臂列 = {arm_cols}")


def tofloat(x):
    try:
        return float(str(x).replace("%", "").strip())
    except Exception:
        return None


def arm_returns(col):
    """⚠ 列是**净值曲线**（`*_equity`），不是日收益 —— 必须先转日收益再复利。
    （首版把净值当日收益 ⇒ 1+eq 连乘 ⇒ inf；本量具错已修，记录在案。）"""
    eq = [tofloat(r.get(col)) for r in rows]
    eq = [v for v in eq if v is not None]
    if len(eq) < 2:
        return []
    return [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq)) if eq[i - 1]]


for arm, c in arm_cols.items():
    rets = arm_returns(c)
    if not rets:
        continue
    eq = 1.0
    for x in rets:
        eq *= (1 + x)
    total = eq - 1
    mu = statistics.fmean(rets)
    sd = statistics.pstdev(rets)
    sharpe = (mu / sd * (244 ** 0.5)) if sd else float("nan")
    log(f"   {arm:9} 总收益={total:+.4%}  日均={mu:+.4%}  日波动={sd:.4%}  年化夏普={sharpe:.2f}")

# 收益集中度（用几何总收益为分母）
combo = arm_cols.get("combo")
if combo:
    rets = arm_returns(combo)
    eq = 1.0
    for x in rets:
        eq *= (1 + x)
    total = eq - 1
    s = sorted(rets, reverse=True)
    log(f"\n   combo 几何总收益 = {total:+.4%}  （日数 {len(rets)}）")
    for k in (10, 20, 30):
        log(f"     前 {k} 日占 = {sum(s[:k]) / total:.1%}")
    log(f"     正收益日 = {sum(1 for x in rets if x > 0)} / {len(rets)}")
    log(f"     |日收益|>5% 的天数 = {sum(1 for x in rets if abs(x) > 0.05)}")

    # 月度复利（日期与日收益对齐：净值第 i 项对应第 i+1 行的日期）
    import collections

    mon = collections.defaultdict(list)
    dts = [r.get("date") or r.get("trade_date") or "" for r in rows]
    for i, x in enumerate(rets, start=1):
        d = str(dts[i]) if i < len(dts) else ""
        if d:
            mon[d[:7]].append(x)
    log("\n   月度（复利）：")
    for m in sorted(mon):
        e = 1.0
        for x in mon[m]:
            e *= (1 + x)
        log(f"     {m}  {e - 1:+.2%}  ({len(mon[m])} 日)")

    # 换仓日 vs 非换仓日（前视阴性对照）
    reb = [str(r.get("is_rebal", "")).strip().lower() in ("1", "true", "yes", "y") for r in rows]
    on = [x for i, x in enumerate(rets, start=1) if i < len(reb) and reb[i]]
    off = [x for i, x in enumerate(rets, start=1) if i < len(reb) and not reb[i]]
    if on and off:
        log(f"\n   换仓日 日均={statistics.fmean(on):+.4%}（{len(on)} 日）"
            f" · 非换仓日 日均={statistics.fmean(off):+.4%}（{len(off)} 日）")

log("")
log("=" * 74)
log("④ 产物 JSON 里的六硬门（自读）")
log("=" * 74)
jp = DRAFTS / "2026-09-25-影子通道阶2-产物-2025-06-01_2026-09-24.json"
try:
    j = json.loads(jp.read_text(encoding="utf-8"))
    if isinstance(j, dict):
        cand = {k: v for k, v in j.items() if k.lower().startswith("h") or "gate" in k.lower()
                or "chk" in k.lower() or "check" in k.lower()}
        if cand:
            for k, v in cand.items():
                log(f"   {k} = {json.dumps(v, ensure_ascii=False)[:180]}")
        else:
            log(f"   顶层键 = {list(j.keys())[:14]}")
    else:
        log(f"   JSON 顶层类型 = {type(j).__name__}")
except Exception as e:
    log(f"   读取失败: {e}")

log("")
log("=" * 74)
if FAILS:
    log(f"复核结论：❌ 未通过（{len(FAILS)} 项）")
    for f in FAILS:
        log("  ❌ " + f)
else:
    log("复核结论：✅ 全部通过")
log("=" * 74)
