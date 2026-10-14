# -*- coding: utf-8 -*-
"""DSH 手动补拉今日日K（2026-09-24 晚间核查 · 断网/待机补齐）
幂等：fetch_daily_kline_safe 内部 upsert；锁残留（pid 已死）会自动清理。
"""
import sys, os, time, logging

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.FileHandler(r"G:\workagent1\stock-tool\logs\dsh_manual_kline_20260924.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)

from app.services.fetch_service import fetch_daily_kline_safe, kline_completeness

t0 = time.time()
print("=== BEFORE ===")
print("completeness:", kline_completeness("2026-09-24"))

res = fetch_daily_kline_safe(incremental_days=5, require_today=True)
print("=== RESULT ===")
print(res)
print("elapsed: %.1f s" % (time.time() - t0))

print("=== AFTER ===")
print("completeness:", kline_completeness("2026-09-24"))
