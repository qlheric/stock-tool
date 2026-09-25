# -*- coding: utf-8 -*-
"""只读：亲验 9-10 备份中的 8-17 87 行是否完整可恢复（不写入生产库）。"""
import sqlite3, json
B = "G:/workagent1/stock-tool/backups/stock_tool_20260910_033000.db"
con = sqlite3.connect("file:" + B + "?mode=ro", uri=True, timeout=20)
con.row_factory = sqlite3.Row
cur = con.cursor()
print("备份文件:", B)
print("备份 strategy_evolution 总行数:", cur.execute("SELECT COUNT(*) FROM strategy_evolution").fetchone()[0])
print("其中 8-17 行数:", cur.execute("SELECT COUNT(*) FROM strategy_evolution WHERE trade_date='2026-08-17'").fetchone()[0])
r = cur.execute("SELECT MIN(rowid) a, MAX(rowid) b FROM strategy_evolution WHERE trade_date='2026-08-17'").fetchone()
print("rowid 区间:", r["a"], "..", r["b"])
print("8-17 策略分布:")
for x in cur.execute("SELECT strategy_type, COUNT(*) n FROM strategy_evolution WHERE trade_date='2026-08-17' GROUP BY strategy_type ORDER BY n DESC"):
    print("   ", x["strategy_type"], x["n"])
print("字段样例（1 行）:")
row = cur.execute("SELECT * FROM strategy_evolution WHERE trade_date='2026-08-17' LIMIT 1").fetchone()
print("   ", json.dumps(dict(row), ensure_ascii=False, default=str)[:400])
con.close()

# 备份保留清单
import glob, os, datetime
print("\n备份清单（PROJECT_ROOT/backups）:")
for f in sorted(glob.glob(r"G:\workagent1\stock-tool\backups\stock_tool_*.db")):
    print("   ", os.path.basename(f), round(os.path.getsize(f)/1048576, 1), "MB",
          datetime.datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d %H:%M:%S"))
