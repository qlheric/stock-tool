# -*- coding: utf-8 -*-
"""DSH 独立复核 · 0950 单（早盘宝静默失败 + 死代理依赖）—— 不用员工脚本（作者不能自证）

复核四问：
  Q1 `_proxy_guard` 是否**真的接线**进 spot_adapter（定义 ≠ 接线）
  Q2 死代理场景下，spot_adapter 是否真走直连（进程内注入死代理，不改系统）
  Q3 `_morning_is_source_failure` 判据在**合成输入**下的正/负两向
  Q4 「今日无入选股票」这句是否已从**故障路径**里消失（只在信息态保留）
"""
import os
import re
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

print("=" * 70)
print("Q1 接线检查：spot_adapter 是否 import 并使用 _proxy_guard")
print("=" * 70)
sa = open(os.path.join(BACKEND, "app", "collectors", "spot_adapter.py"), encoding="utf-8").read()
imports_guard = bool(re.search(r"from\s+app\.collectors\s+import\s+.*_proxy_guard|import\s+_proxy_guard", sa))
uses_guard = len(re.findall(r"_proxy_guard\.", sa))
print("  import _proxy_guard =", imports_guard)
print("  调用 _proxy_guard.* 次数 =", uses_guard)
for m in re.finditer(r"(?m)^.*_proxy_guard\..*$", sa):
    print("     ", m.group(0).strip()[:110])
print("  ⇒", "✅ 已接线" if (imports_guard and uses_guard) else "❌ 只是定义了没用（死代码）")

print()
print("=" * 70)
print("Q2 死代理场景：进程内注入死代理，看快照是否仍能取到")
print("=" * 70)
os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"
os.environ["http_proxy"] = "http://127.0.0.1:9"
os.environ["https_proxy"] = "http://127.0.0.1:9"
import urllib.request
print("  getproxies() =", urllib.request.getproxies())
try:
    from app.collectors import _proxy_guard
    print("  _proxy_guard.system_proxy_alive() =", _proxy_guard.system_proxy_alive())
    print("  _proxy_guard.should_force_direct() =", _proxy_guard.should_force_direct())
    print("  _proxy_guard.describe() =", _proxy_guard.describe()[:120])
except Exception as e:  # noqa: BLE001
    print("  ❌ 导入失败:", str(e)[:160])

try:
    from app.collectors.spot_adapter import fetch_spot
    spot = fetch_spot(require_fund=True)
    print("  死代理下 fetch_spot 返回 =", len(spot))
    print("  ⇒", "✅ 已绕开死代理" if len(spot) > 1000 else "❌ 仍被死代理挡住（返回 %d）" % len(spot))
except Exception as e:  # noqa: BLE001
    print("  ❌ fetch_spot 失败:", type(e).__name__, str(e)[:160])
finally:
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ.pop(k, None)

print()
print("=" * 70)
print("Q3 `_morning_is_source_failure` 合成分支（正/负两向）")
print("=" * 70)
try:
    from app.collectors.jobs import _morning_is_source_failure as f
    cases = [
        ("scanned=0 无 status（今日事故形状）", {"scanned": 0}, True),
        ("scanned=0 但 status=pending（竞价未开始）", {"scanned": 0, "status": "pending"}, False),
        ("scanned=0 但 is_trade_day=False", {"scanned": 0, "is_trade_day": False}, False),
        ("scanned=5531 results=[]（正常无入选）", {"scanned": 5531, "results": []}, False),
        ("scanned=5531 results=[..]（有入选）", {"scanned": 5531, "results": [1, 2]}, False),
    ]
    bad = 0
    for label, payload, expect in cases:
        got = bool(f(payload))
        ok = (got == expect)
        bad += 0 if ok else 1
        print("  [{}] {:<42s} 期望={} 实测={}".format("PASS" if ok else "FAIL", label, expect, got))
    print("  ⇒ 失败数 =", bad)
except Exception as e:  # noqa: BLE001
    print("  ❌ 无法调用:", type(e).__name__, str(e)[:200])

print()
print("=" * 70)
print("Q4 「今日无入选股票」是否已从故障路径消失")
print("=" * 70)
jp = open(os.path.join(BACKEND, "app", "collectors", "jobs.py"), encoding="utf-8").read()
m = re.search(r"def _run_morning\(\) -> None:(.*?)\ndef ", jp, re.S)
body = m.group(1) if m else ""
print("  _run_morning 里出现「今日无入选股票」次数 =", body.count("今日无入选股票"))
print("  _run_morning 里出现 `_morning_is_source_failure` 次数 =", body.count("_morning_is_source_failure"))
print("  ---- _run_morning 正文 ----")
for ln in body.splitlines()[:26]:
    print("   ", ln[:120])
