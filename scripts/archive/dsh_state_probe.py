# -*- coding: utf-8 -*-
"""断网后状态探针（只读 + 计数）：快讯/K线/情绪/指标 覆盖度与最新时点。
零副作用：只 SELECT，不写入。
"""
import os
import sqlite3
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.normpath(os.path.join(HERE, "..", "..", "data", "stock_tool.db"))
if not os.path.exists(DB):
    # fallback: locate any .db under backend/data
    base = os.path.normpath(os.path.join(HERE, "..", "data"))
    cands = [f for f in os.listdir(base) if f.endswith(".db")] if os.path.isdir(base) else []
    if not cands:
        print("DB NOT FOUND under", base)
        sys.exit(1)
    DB = os.path.join(base, cands[0])

print("DB =", DB)
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
cur = con.cursor()


def q(sql, args=()):
    try:
        return cur.execute(sql, args).fetchall()
    except Exception as e:
        return [("ERR", str(e))]


today = datetime.now().strftime("%Y-%m-%d")
now = datetime.now()

tables = [r[0] for r in q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("tables =", len(tables))

checks = [
    ("news_flash", "count(*)", None, None),
    ("news_flash", "max(publish_time)", None, None),
    ("news_flash", "count(*)", "publish_time >= ?", (today + " 00:00:00",)),
    ("kline_daily", "max(trade_date)", None, None),
    ("kline_daily", "count(distinct ts_code)", "trade_date = (SELECT max(trade_date) FROM kline_daily)", None),
    ("stock_daily", "max(trade_date)", None, None),
    ("stock_basic", "count(*)", None, None),
    ("sentiment_daily", "max(trade_date)", None, None),
    ("mood_index", "max(trade_date)", None, None),
    ("realtime_alert", "count(*)", None, None),
    ("realtime_alert", "max(created_at)", None, None),
    ("realtime_alert", "count(*)", "created_at >= ?", (today + " 00:00:00",)),
]
for tbl, expr, where, args in checks:
    if tbl not in tables:
        print(f"{tbl:18s} {expr:24s} <no table>")
        continue
    sql = f"SELECT {expr} FROM {tbl}"
    if where:
        sql += " WHERE " + where
    try:
        rows = cur.execute(sql, args or ()).fetchall()
        print(f"{tbl:18s} {expr:24s} = {rows[0][0]}")
    except Exception as e:
        print(f"{tbl:18s} {expr:24s} ERR {e}")

# 与断网窗口相关：最近 3 小时各表写入（若有时间列）
print("\n-- 最近写入（若有 ts/created_at 列）--")
for tbl in ("news_flash", "realtime_alert"):
    if tbl not in tables:
        continue
    cols = [r[1] for r in q(f"PRAGMA table_info({tbl})")]
    tcol = next((c for c in ("created_at", "publish_time", "created_time", "ts") if c in cols), None)
    if not tcol:
        print(f"{tbl}: no time col; cols={cols[:12]}")
        continue
    since = (now - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    n = cur.execute(f"SELECT count(*) FROM {tbl} WHERE {tcol} >= ?", (since,)).fetchone()[0]
    print(f"{tbl}.{tcol} 最近3h = {n}")

# 近 6 小时按小时分布（快讯）
if "news_flash" in tables:
    print("\n-- news_flash 近 8 小时按小时 --")
    rows = q("SELECT substr(publish_time,1,13) h, count(*) FROM news_flash "
             "WHERE publish_time >= ? GROUP BY h ORDER BY h", ((now - timedelta(hours=8)).strftime("%Y-%m-%d %H"),))
    for r in rows:
        print("   ", r[0], r[1])

con.close()
print("\nDONE", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
