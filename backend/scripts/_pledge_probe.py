"""探测股权质押接口（每个调用 20s 超时保护）。"""
import concurrent.futures as cf

import akshare as ak

NAMES = ["stock_gpzy_profile_em", "stock_gpzy_pledge_ratio_em", "stock_gpzy_pledge_ratio_detail_em",
         "stock_zyjs_ths", "stock_restricted_release_queue_em", "stock_zypl_em"]


def probe_one(name):
    fn = getattr(ak, name, None)
    if fn is None:
        return f"[MISS] {name}: 接口不存在"
    try:
        df = fn()
        return f"[OK] {name}: rows={len(df)} cols={list(df.columns)[:14]}"
    except Exception as exc:  # noqa: BLE001
        return f"[FAIL] {name}: {type(exc).__name__} {exc}"


out = open(r"G:/workagent1/stock-tool/backend/scripts/_pledge_probe.txt", "w", encoding="utf-8")
with cf.ThreadPoolExecutor(max_workers=3) as pool:
    futures = {pool.submit(probe_one, n): n for n in NAMES}
    for fut in cf.as_completed(futures, timeout=150):
        n = futures[fut]
        try:
            out.write(fut.result(timeout=25) + "\n")
        except Exception as exc:  # noqa: BLE001
            out.write(f"[TIMEOUT] {n}: {exc}\n")
        out.flush()
out.close()
print("done")
