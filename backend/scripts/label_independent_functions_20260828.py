# -*- coding: utf-8 -*-
"""早盘宝/尾盘宝整体层标注为"独立/1.0"（维度/板块层保持进化）"""
import sqlite3

conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db", timeout=120)
cur = conn.cursor()
# strategy_skill_weight: morning/tail 整体 (board='全部') → 独立/1.0
n = cur.execute(
    "SELECT COUNT(*) FROM strategy_skill_weight WHERE strategy_type IN ('morning','tail') AND board='全部'"
).fetchone()[0]
cur.execute(
    "UPDATE strategy_skill_weight SET status='独立', weight=1.0 "
    "WHERE strategy_type IN ('morning','tail') AND board='全部'"
)
print(f"strategy_skill_weight: {n} 行整体层 → 独立/1.0")
# master_strategy: morning/tail 整体 (board='全部') → 独立/1.0
n = cur.execute(
    "SELECT COUNT(*) FROM master_strategy WHERE strategy_type IN ('morning','tail') AND board='全部'"
).fetchone()[0]
cur.execute(
    "UPDATE master_strategy SET status='独立', weight=1.0 "
    "WHERE strategy_type IN ('morning','tail') AND board='全部'"
)
print(f"master_strategy: {n} 行整体层 → 独立/1.0")
# evolution_skill: morning/tail 的 all 技能 → 独立/1.0
n = cur.execute(
    "SELECT COUNT(*) FROM evolution_skill WHERE strategy_type IN ('morning','tail') AND skill_key='all'"
).fetchone()[0]
cur.execute(
    "UPDATE evolution_skill SET status='独立', weight=1.0 "
    "WHERE strategy_type IN ('morning','tail') AND skill_key='all'"
)
print(f"evolution_skill: {n} 行 all 技能 → 独立/1.0")
conn.commit()
conn.close()
print("完成")
