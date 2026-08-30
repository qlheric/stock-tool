# -*- coding: utf-8 -*-
"""查 concept_board 数据分布 + 重复板块 + Session 配置"""
import sqlite3

conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = conn.cursor()
print("BK0690 rows:")
for r in cur.execute(
    "SELECT concept_code, concept_name, trade_date FROM concept_board WHERE concept_code='BK0690' ORDER BY trade_date DESC LIMIT 5"
).fetchall():
    print("  ", r)
print("boards by trade_date:")
for r in cur.execute("SELECT trade_date, COUNT(*) FROM concept_board GROUP BY trade_date ORDER BY trade_date DESC").fetchall():
    print("  ", r)
print("dup concept_code within same trade_date:")
for r in cur.execute(
    "SELECT trade_date, concept_code, COUNT(*) c FROM concept_board GROUP BY trade_date, concept_code HAVING c > 1 LIMIT 5"
).fetchall():
    print("  ", r)
conn.close()

print()
print("SessionLocal config:")
from app.core.database import sessionmaker, engine
print("  sessionmaker:", sessionmaker)
try:
    from app.core.database import SessionLocal
    print("  SessionLocal:", SessionLocal)
except Exception as e:
    print("  ERR", e)
