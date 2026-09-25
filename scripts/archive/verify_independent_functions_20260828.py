# -*- coding: utf-8 -*-
"""重跑进化轮 + 验证 morning/tail 整体层标注"""
import sqlite3

from app.services.master_strategy_service import run_evolution_round

r = run_evolution_round()
print("round:", r.get("round"), "skills:", r.get("skills"))

c = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
print("--- strategy_skill_weight 整体层 (board='全部') morning/tail ---")
for row in c.execute(
    "SELECT environment, board, strategy_type, weight, status, sample_count FROM strategy_skill_weight "
    "WHERE strategy_type IN ('morning','tail') AND board='全部' ORDER BY strategy_type"
).fetchall():
    print("  ", row)
print("--- master_strategy morning 全部行 ---")
for row in c.execute(
    "SELECT environment, board, strategy_type, weight, status, sample_count FROM master_strategy "
    "WHERE strategy_type='morning' ORDER BY board LIMIT 15"
).fetchall():
    print("  ", row)
print("--- master_strategy 全部(整体)行计数 ---")
print("  ", c.execute("SELECT COUNT(*) FROM master_strategy WHERE board='全部'").fetchone()[0])
c.close()
