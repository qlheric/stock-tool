# -*- coding: utf-8 -*-
"""干净测试：死代理下，**不显式 import _proxy_guard**，只 import spot_adapter 取快照。
   ⇒ 若返回 0 条 = 护栏只在「有人显式 import 它」时才生效（未真正接线）
   ⇒ 若返回千条 = 它通过 import 链自动生效
另测：显式 import _proxy_guard 之后，urllib 的 getproxies 是否被改（判断它是不是靠全局打补丁）。
"""
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

# 注入死代理（只在本进程，不动系统）
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ[k] = "http://127.0.0.1:9"

import urllib.request  # noqa: E402

print("注入死代理后 getproxies() =", urllib.request.getproxies())
print("_proxy_guard 是否已在 sys.modules =", "app.collectors._proxy_guard" in sys.modules)
print("spot_adapter 是否已在 sys.modules =", "app.collectors.spot_adapter" in sys.modules)

print("\n--- 干净路径：只 import spot_adapter ---")
from app.collectors.spot_adapter import fetch_spot  # noqa: E402
print("import 后 _proxy_guard 是否被连带加载 =", "app.collectors._proxy_guard" in sys.modules)
print("import 后 getproxies() =", urllib.request.getproxies())
try:
    spot = fetch_spot(require_fund=True)
    print("死代理下 fetch_spot 返回 =", len(spot))
    print("⇒", "✅ 自动接线生效" if len(spot) > 1000 else "❌ 未接线：返回 %d 条" % len(spot))
except Exception as e:  # noqa: BLE001
    print("❌ fetch_spot 异常:", type(e).__name__, str(e)[:200])
