# -*- coding: utf-8 -*-
"""查今日 K 线实际落库进度 + WAL"""
import os
import sqlite3

p = r"G:\workagent1\stock-tool\data\stock_tool.db"
conn = sqlite3.connect(p)
cur = conn.cursor()
print("kline_daily 按日期计数(近4日):")
for r in cur.execute(
    "SELECT trade_date, COUNT(*) FROM kline_daily GROUP BY trade_date ORDER BY trade_date DESC LIMIT 4"
).fetchall():
    print("  ", r)
print("8-28 再查:", cur.execute("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-08-28'").fetchone()[0])
conn.close()
wal = p + "-wal"
print("WAL size:", os.path.getsize(wal) if os.path.exists(wal) else "no wal")
print("main db size:", os.path.getsize(p))
