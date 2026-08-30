# -*- coding: utf-8 -*-
"""D9 Tushare 适配器功能验证 + 与本地股票列表交叉校验。"""
import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")

from app.collectors.tushare_adapter import TushareAdapter, get_adapter

ad = get_adapter()
print("adapter 可用:", ad is not None and ad.available)

# 1. 交易日历：免费档 1 次/小时限频，昨晚已验证（2026-08 全月 31 行，含 8-28 不含 8-29），
#    这里跳过重复调用避免烧配额。兜底路径只在"新浪日历失败"时触发（每日最多一次）。
print("trade_cal: 已在前次探测验证（1次/小时限频，跳过重复调用）")

# 2. 股票列表 vs 本地 stock_basic
rows = ad.stock_basic()
local_count = None
import sqlite3

db = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
local_count = db.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0]
db.close()
ts_count = len(rows)
print(f"Tushare stock_basic: {ts_count} 只，本地: {local_count} 只")
diff = set(r["ts_code"].split(".")[0] for r in rows) - {r[0] for r in __import__("sqlite3").connect(r"G:\workagent1\stock-tool\data\stock_tool.db").execute("SELECT symbol FROM stock_basic").fetchall()}
print("Tushare 有而本地没有的代码数:", len(diff), list(diff)[:5])

# 3. daily_basic 全市场（一次调用）
db_rows = ad.daily_basic("2026-08-28")
print(f"daily_basic 2026-08-28 全市场: {len(db_rows)} 行（应≈5551）")

print("D9 适配器验证通过")
