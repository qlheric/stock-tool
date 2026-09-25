# -*- coding: utf-8 -*-
"""只读：独立亲验 P0（strategy_evolution 8-17 缺失）+ 快讯最终计数。"""
import sqlite3
DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True, timeout=15)
con.row_factory = sqlite3.Row
cur = con.cursor()

print("=== strategy_evolution 现状 ===")
r = cur.execute("SELECT COUNT(*) AS n, MIN(rowid) AS minid, MAX(rowid) AS maxid FROM strategy_evolution").fetchone()
print("  总行数=%s min(rowid)=%s max(rowid)=%s" % (r["n"], r["minid"], r["maxid"]))
r2 = cur.execute("SELECT MIN(trade_date) AS mn, MAX(trade_date) AS mx, COUNT(DISTINCT trade_date) AS days FROM strategy_evolution").fetchone()
print("  最早日期=%s 最晚日期=%s 覆盖天数=%s" % (r2["mn"], r2["mx"], r2["days"]))
print("  按日计数（前 6 天）:")
for x in cur.execute("SELECT trade_date, COUNT(*) AS n FROM strategy_evolution GROUP BY trade_date ORDER BY trade_date LIMIT 6"):
    print("    ", x["trade_date"], x["n"])
print("  8-17 行数:", cur.execute("SELECT COUNT(*) FROM strategy_evolution WHERE trade_date='2026-08-17'").fetchone()[0])

print("\n=== 备份对照（9-10 03:30 备份）===")
try:
    b = sqlite3.connect("file:G:/workagent1/stock-tool/data/backups/stock_tool_20260910_033000.db?mode=ro", uri=True)
    print("  备份总行数:", b.execute("SELECT COUNT(*) FROM strategy_evolution").fetchone()[0])
    print("  备份 8-17 行数:", b.execute("SELECT COUNT(*) FROM strategy_evolution WHERE trade_date='2026-08-17'").fetchone()[0])
    b.close()
except Exception as e:
    print("  备份读取失败:", e)

print("\n=== 快讯最终计数 ===")
print("  今日(9-11)条数:", cur.execute("SELECT COUNT(*) FROM news_flash WHERE publish_time>='2026-09-11'").fetchone()[0])
print("  库内总数:", cur.execute("SELECT COUNT(*) FROM news_flash").fetchone()[0])
print("  最新:", cur.execute("SELECT MAX(publish_time) FROM news_flash").fetchone()[0])
con.close()
