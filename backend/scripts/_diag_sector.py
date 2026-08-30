# -*- coding: utf-8 -*-
"""诊断：行业分类覆盖率 v2。"""
import sys
import sqlite3

sys.stdout.reconfigure(errors="replace")
con = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = con.cursor()
total = cur.execute("SELECT COUNT(*) FROM stock_basic WHERE is_active=1").fetchone()[0]
covered = cur.execute(
    "SELECT COUNT(*) FROM stock_basic WHERE is_active=1 AND symbol IN (SELECT symbol FROM stock_board)"
).fetchone()[0]
print(f"活跃股 {total}，有分类 {covered}，缺口 {total - covered}")
rows = cur.execute(
    "SELECT symbol, name FROM stock_basic WHERE is_active=1 AND symbol NOT IN (SELECT symbol FROM stock_board) LIMIT 30"
).fetchall()
print("未分类样例:")
for r in rows:
    print(f"  {r[0]} {r[1]}")
n = cur.execute("SELECT COUNT(DISTINCT board) FROM stock_board").fetchone()[0]
print("StockBoard 行业数:", n)
boards = cur.execute("SELECT board, COUNT(*) c FROM stock_board GROUP BY board ORDER BY c DESC LIMIT 8").fetchall()
print("主要行业:")
for b in boards:
    print(f"  {b[0]}: {b[1]}")
con.close()
