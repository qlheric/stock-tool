# -*- coding: utf-8 -*-
"""验证 market_service.get_overview 容错修复: 乐咕失败时降级, 不抛异常"""
import time, json

t0 = time.time()
from app.services.market_service import get_overview, _get_market_activity

try:
    act = _get_market_activity()
    print(f"_get_market_activity -> {type(act).__name__} len={len(act)} (空=乐咕盘中降级生效)")
except Exception as e:
    print(f"_get_market_activity 仍抛异常: {type(e).__name__}: {e}")

t1 = time.time()
try:
    data = get_overview(use_cache=False)
    dt_ = time.time() - t1
    print(f"get_overview OK 耗时 {dt_:.1f}s")
    print("indexes:", [i["code"] for i in data["indexes"][:4]])
    print("breadth:", {k: v for k, v in data["breadth"].items() if k != "activity"})
    print("temperature:", data["temperature"]["score"], data["temperature"]["label"])
except Exception as e:
    print(f"get_overview 仍失败: {type(e).__name__}: {e}")
print(f"总耗时 {time.time()-t0:.1f}s")
