# -*- coding: utf-8 -*-
"""独立战法落实：清理 microdragon/rebound 的历史进化行 + 重跑进化验证"""
import sqlite3

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
conn = sqlite3.connect(DB, timeout=120)
cur = conn.cursor()
for table, col in (("strategy_skill_weight", "strategy_type"), ("master_strategy", "strategy_type")):
    n = cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} IN ('microdragon','rebound')").fetchone()[0]
    if n:
        cur.execute(f"DELETE FROM {table} WHERE {col} IN ('microdragon','rebound')")
        print(f"{table}: 删除 {n} 行独立战法残留")
    else:
        print(f"{table}: 无独立战法行")
# evolution_skill: 状态改为"独立"/权重 1.0（保留参考记录）
n = cur.execute("SELECT COUNT(*) FROM evolution_skill WHERE strategy_type IN ('microdragon','rebound')").fetchone()[0]
if n:
    cur.execute("UPDATE evolution_skill SET status='独立', weight=1.0 WHERE strategy_type IN ('microdragon','rebound')")
    print(f"evolution_skill: {n} 行标记为独立/1.0")
conn.commit()
conn.close()
print("清理完成")
