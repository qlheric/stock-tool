"""上线前预检（只读）：应用能否导入、路由是否在册、job 数、新服务模块可加载。"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.main as m  # noqa: E402

def collect(routes, prefix=""):
    out = []
    for r in routes:
        p = getattr(r, "path", None)
        sub = getattr(r, "routes", None)
        if sub:
            out.extend(collect(sub, prefix + (p or "")))
        elif p is not None:
            out.append(prefix + p)
    return out


print("app.routes 顶层数 =", len(m.app.routes), "（_IncludedRouter 惰性包装，静态遍历不可靠）")

# —— 权威判据：用 TestClient 进程内真打路由 ——
from fastapi.testclient import TestClient  # noqa: E402

tok = getattr(m.settings, "access_token", "") or ""
hdrs = {"Authorization": f"Bearer {tok}"} if tok else {}
client = TestClient(m.app)
print("access_token 已配置:", bool(tok))
for ep in (
    "/api/v1/evolution/line-progress-v2",
    "/api/v1/evolution/ultimate-plan",
    "/api/v1/evolution/ultimate-strategy",
    "/api/v1/evolution/ultimate-validation",
):
    try:
        r = client.get(ep, headers=hdrs)
        print(f"  [{r.status_code}] {ep}  ({len(r.content)} B)")
    except Exception as e:  # noqa: BLE001
        print(f"  [ERR] {ep}  {type(e).__name__}: {e}")
print("是否含 ultimate-strategy : 见上方 TestClient 实测")

from app.collectors import scheduler  # noqa: E402

js = scheduler.build_scheduler().get_jobs()
print("scheduler jobs =", len(js), "| realtime_alert in:", any(j.id == "realtime_alert" for j in js))

for mod in ("app.services.ultimate_strategy_service", "app.services.factor_combo_service",
            "app.services.shadow_service", "app.services.realtime_alert_service"):
    try:
        __import__(mod)
        print("  import OK :", mod)
    except Exception as e:  # noqa: BLE001
        print("  import FAIL:", mod, type(e).__name__, e)
