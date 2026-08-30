# -*- coding: utf-8 -*-
"""b19 启动预检（只读）: 表结构 / 样本 / 覆盖度"""
import sqlite3, datetime as dt

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
conn = sqlite3.connect(DB)
cur = conn.cursor()

def cols(table):
    try:
        return [r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception as e:
        return [f"ERR {e}"]

print("== 1. 表结构 ==")
for t in ("strategy_skill_weight", "master_strategy", "evolution_round"):
    c = cols(t)
    has_board = "board" in c
    print(f"{t}: board列={'✅' if has_board else '❌ 缺'} | 列: {c}")

print()
print("== 2. strategy_skill_weight 现状 ==")
try:
    rows = cur.execute("SELECT strategy_type, COUNT(*) FROM strategy_skill_weight GROUP BY strategy_type ORDER BY COUNT(*) DESC").fetchall()
    for r in rows[:15]:
        print("  ", r)
except Exception as e:
    print("  ERR", e)

print()
print("== 3. master_strategy 现状 ==")
try:
    rows = cur.execute("SELECT environment, board, strategy_type, weight FROM master_strategy ORDER BY weight DESC LIMIT 8").fetchall()
    for r in rows:
        print("  ", r)
except Exception as e:
    print("  ERR", e)

print()
print("== 4. 样本数（strategy_evolution 按 strategy_type, 需回填窗口） ==")
try:
    rows = cur.execute(
        "SELECT strategy_type, COUNT(*) FROM strategy_evolution GROUP BY strategy_type ORDER BY COUNT(*) DESC"
    ).fetchall()
    for r in rows:
        print("  ", r)
except Exception as e:
    print("  ERR", e)

print()
print("== 5. StockBoard 覆盖 vs StockBasic ==")
try:
    sb = cur.execute("SELECT COUNT(DISTINCT symbol) FROM stock_board").fetchone()[0]
    basic = cur.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0]
    print(f"  StockBoard 去重股票={sb}, StockBasic={basic}")
except Exception as e:
    print("  ERR", e)

print()
print("== 6. 概念板块覆盖 ==")
try:
    for t in ("concept_board", "concept_member"):
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t}: {n}")
    last = cur.execute("SELECT MAX(trade_date), COUNT(DISTINCT concept_code) FROM concept_board").fetchone()
    print("  concept_board 最新日期/覆盖板块数:", last)
except Exception as e:
    print("  ERR", e)

conn.close()
