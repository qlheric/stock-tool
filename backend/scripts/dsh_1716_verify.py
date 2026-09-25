# -*- coding: utf-8 -*-
"""1716 验收：独立复核三处生产改动 + 除权正面对照 + 他两条「无害」判定。

不引用 Claude/通道读数。判据面：本单 §一/§四。
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

BACKEND = Path(r"G:\workagent1\stock-tool\backend")
sys.path.insert(0, str(BACKEND))

log = lambda m: print(m, flush=True)  # noqa: E731
FAILS = []


def ck(d, c, detail=""):
    log(f"  {'✅' if c else '❌'} {d}" + (f"  ← {detail}" if detail else ""))
    if not c:
        FAILS.append(d)


log("=" * 74)
log("① 三支生产件指纹（我自算 md5）")
log("=" * 74)
CLAIM = {
    "app/services/forward_return.py": ("7128", "ca9139289ef6cff139576d0cde3d19a2"),
    "app/services/screener_service.py": ("45481", "52a2ec4ffa3540a3c0f3c1f15c5f7c43"),
    "app/services/factor_combo_service.py": ("13530", "bd484e30fe821eef2df1887ee1a0db24"),
}
for f, (sz, md5) in CLAIM.items():
    p = BACKEND / f
    b = p.read_bytes()
    got = hashlib.md5(b).hexdigest()
    ck(f"{f.split('/')[-1]:28} {len(b)}B", len(b) == int(sz) and got == md5,
       f"md5={got[:16]} 自报={md5[:16]}")

log("")
log("=" * 74)
log("② `compute_ret20` 的死守卫（他 §三 的前提更正，我自己读源码核）")
log("=" * 74)
src = (BACKEND / "app/services/direction_filter.py").read_text(encoding="utf-8").splitlines()
for i in range(55, 63):
    if i < len(src):
        log(f"   L{i+1}: {src[i]}")
fl = next((i for i, l in enumerate(src) if "float(v)" in l), -1)
nn = next((i for i, l in enumerate(src) if "is None for v in hist" in l), -1)
ck("`float()` 在 `None` 守卫**之前** ⇒ 守卫不可达（TypeError 先抛）", 0 < fl < nn,
   f"float@L{fl+1} < guard@L{nn+1}")

log("")
log("=" * 74)
log("③ 生产选股三条件的除权正面对照（我亲跑 `eval_condition`）")
log("=" * 74)
from app.core.database import SessionLocal  # noqa: E402
from app.models.kline import KlineDaily  # noqa: E402
from app.services.screener_service import eval_condition  # noqa: E402

db = SessionLocal()
CASES = [("002961.SZ", "2026-09-23"), ("300908.SZ", "2026-09-14"), ("300803.SZ", "2026-09-22")]
for ts, d in CASES:
    rows = (db.query(KlineDaily).filter(KlineDaily.ts_code == ts, KlineDaily.trade_date <= d)
            .order_by(KlineDaily.trade_date.desc()).limit(320).all())
    kl = list(reversed(rows))
    out = []
    for cond in ("momentum_12m", "volatility_low", "trend_strength"):
        try:
            ok, desc = eval_condition(cond, kl, {})
            out.append(f"{cond}={ok}({desc.split('（')[0][-12:]})")
        except Exception as e:  # noqa: BLE001
            out.append(f"{cond}=EXC({type(e).__name__})")
    log(f"   {ts} @{d} 根数={len(kl)}")
    for o in out:
        log(f"      {o}")

log("")
log("=" * 74)
log("④ 他两条「无害」判定抽验 —— morning_service.py:1089 是否真同交易日")
log("=" * 74)
ms = (BACKEND / "app/services/morning_service.py").read_text(encoding="utf-8").splitlines()
for i in range(1050, 1092):
    if i < len(ms) and any(k in ms[i] for k in ("pick_date", "trade_date", "day_pct", "today", "KlineDaily")):
        log(f"   L{i+1}: {ms[i].strip()[:112]}")

log("")
log("=" * 74)
log("⑤ factor_combo 的 NULL 语义（B1）")
log("=" * 74)
fc = (BACKEND / "app/services/factor_combo_service.py").read_text(encoding="utf-8").splitlines()
for i, l in enumerate(fc[:100], 1):
    if any(k in l for k in ("pct or 0", "_ret20", "_vol20", "def _ret20", "def _vol20", "cum_return_pct", "fwd5")):
        log(f"   L{i}: {l.strip()[:112]}")

db.close()
log("")
log("=" * 74)
log("复核结论：" + ("✅ 全部通过" if not FAILS else f"❌ 未通过（{len(FAILS)}）"))
for f in FAILS:
    log("  ❌ " + f)
log("=" * 74)
