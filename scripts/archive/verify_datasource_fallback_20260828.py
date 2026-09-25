# -*- coding: utf-8 -*-
"""验证: 指数腾讯兜底 + 实时行情新浪兜底 + overview 正常路径"""
import time

t0 = time.time()
print("== 1. 腾讯备用源指数 _get_index_spot_tx ==")
from app.services.market_service import _get_index_spot_tx
tx = _get_index_spot_tx()
print(f"keys={list(tx.keys())}")
if tx:
    k = "sh000001"
    q = tx.get(k) or tx.get("000001")
    print(f"sample {k}:", {kk: q.get(kk) for kk in ("code", "name", "close", "pct_chg", "open", "high", "low", "volume", "amount")})

print()
print("== 2. 新浪 hq A股兜底 get_ashare_quotes ==")
from app.collectors.sina_realtime_adapter import SinaRealtimeAdapter
sa = SinaRealtimeAdapter().get_ashare_quotes(["sh000001", "sz399001", "sh600519"])
print(f"count={len(sa)}")
for q in sa[:3]:
    print({kk: q.get(kk) for kk in ("key", "name", "close", "pre_close", "change", "pct_chg", "time")})

print()
print("== 3. get_realtime_quotes 正常路径 ==")
from app.services.market_service import get_realtime_quotes
rq = get_realtime_quotes()
print(f"quotes={len(rq.get('quotes', []))} ts={rq.get('ts')}")
for q in rq.get("quotes", [])[:2]:
    print({kk: q.get(kk) for kk in ("key", "name", "close", "pct_chg")})

print()
print("== 4. get_overview 正常路径（新浪主源） ==")
from app.services.market_service import get_overview
ov = get_overview(use_cache=False)
print(f"indexes={[i['code'] for i in ov['indexes'][:4]]} temp={ov['temperature']['score']} {ov['temperature']['label']}")
print(f"总耗时 {time.time()-t0:.1f}s")
