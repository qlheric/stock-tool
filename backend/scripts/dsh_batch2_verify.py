# -*- coding: utf-8 -*-
"""batch2 验收：① 死守卫（最关键）② 6 处交付件指纹。"""
import hashlib
import sys
from pathlib import Path

B = Path(r"G:\workagent1\stock-tool\backend")
sys.path.insert(0, str(B))
log = lambda m: print(m, flush=True)  # noqa: E731

log("=" * 72)
log("① 死守卫：None 守卫是否已先于 float()（读源码）")
log("=" * 72)
src = (B / "app/services/direction_filter.py").read_text(encoding="utf-8").splitlines()
for i in range(55, 66):
    if i < len(src):
        log(f"   L{i+1}: {src[i]}")

log("")
log("   —— 行为验证（亲跑）——")
from app.services.direction_filter import compute_ret20  # noqa: E402

# A) 含 None 的序列：改前应 TypeError，改后应 None
try:
    r = compute_ret20([0.01] * 19 + [None], 20)
    log(f"   A) 含 None 序列 ⇒ 返回 {r!r}   {'✅ 未抛异常（改后正确）' if r is None else '⚠ 非 None'}")
except TypeError as e:
    log(f"   A) 含 None 序列 ⇒ TypeError: {e}   ❌ 守卫仍不可达")
except Exception as e:  # noqa: BLE001
    log(f"   A) 含 None 序列 ⇒ {type(e).__name__}: {e}")

# B) 正常序列：应与改前逐位一致
r2 = compute_ret20([0.001] * 20, 20)
expect = (1.001 ** 20) - 1
log(f"   B) 正常序列 ⇒ {r2!r}；手工 Π(1+r)-1 = {expect!r} ⇒ "
    f"{'✅ 逐位一致' if r2 == expect else '❌ 不一致'}")

# C) 短序列：仍应 None（边界未破）
log(f"   C) 短序列(19) ⇒ {compute_ret20([0.01] * 19, 20)!r}  {'✅' if compute_ret20([0.01]*19, 20) is None else '❌'}")

log("")
log("=" * 72)
log("② 6 处交付件 + 1 新 helper（我自算指纹）")
log("=" * 72)
FILES = ["app/services/direction_filter.py", "app/services/rebound_service.py",
         "app/services/strategy_evolve_params.py", "app/services/profit_effect_service.py",
         "app/services/tail_service.py", "app/signals/price_levels.py",
         "app/services/forward_return.py"]
for f in FILES:
    p = B / f
    if p.exists():
        b = p.read_bytes()
        log(f"   {f.split('/')[-1]:28} {len(b):7} B  md5={hashlib.md5(b).hexdigest()[:16]}")
    else:
        log(f"   {f}  缺失")

log("")
log("③ 新 helper `max_cum_gain_pct` 是否委托 cum_return_pct（禁第二份累乘）")
log("=" * 72)
fr = (B / "app/services/forward_return.py").read_text(encoding="utf-8").splitlines()
s = next((i for i, l in enumerate(fr) if "def max_cum_gain_pct" in l), -1)
if s >= 0:
    for i in range(s, min(s + 22, len(fr))):
        log(f"   L{i+1}: {fr[i][:118]}")
else:
    log("   ❌ 未找到 max_cum_gain_pct")
