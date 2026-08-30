# -*- coding: utf-8 -*-
"""检查 evolution_skill 板块级技能"""
import sqlite3

c = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
total = c.execute("SELECT COUNT(*) FROM evolution_skill").fetchone()[0]
board_rows = c.execute("SELECT COUNT(*) FROM evolution_skill WHERE skill_key LIKE 'board:%'").fetchone()[0]
print(f"总技能={total} 板块级(board:)= {board_rows}")
print("--- 全部技能(按 sample_count 降序) ---")
for r in c.execute(
    "SELECT environment, strategy_type, skill_key, status, weight, sample_count FROM evolution_skill "
    "ORDER BY sample_count DESC LIMIT 18"
).fetchall():
    print("  ", r)
c.close()
