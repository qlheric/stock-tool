# -*- coding: utf-8 -*-
"""查缺 8-28 K线的股票"""
import sqlite3

conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = conn.cursor()
rows = cur.execute(
    "SELECT b.symbol, b.name FROM stock_basic b WHERE b.is_active=1 AND b.symbol NOT IN "
    "(SELECT DISTINCT substr(ts_code, 1, 6) FROM kline_daily WHERE trade_date='2026-08-28') LIMIT 20"
).fetchall()
print("缺 8-28 K线的活跃股:", rows if rows else "无（全部覆盖）")
total = cur.execute("SELECT COUNT(*) FROM stock_basic WHERE is_active=1").fetchone()[0]
print("活跃股总数:", total)
conn.close()
