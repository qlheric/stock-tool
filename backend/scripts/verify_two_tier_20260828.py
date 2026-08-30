# -*- coding: utf-8 -*-
"""验证两级权重下发结果"""
import sqlite3

c = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
total = c.execute("SELECT COUNT(*) FROM strategy_skill_weight").fetchone()[0]
l1 = c.execute("SELECT COUNT(*) FROM strategy_skill_weight WHERE board != '全部'").fetchone()[0]
l2 = c.execute("SELECT COUNT(*) FROM strategy_skill_weight WHERE board = '全部'").fetchone()[0]
print(f"总行数={total} (L1板块级={l1}, L2总兜底={l2})")
print("--- L2 总兜底（board=全部）---")
for r in c.execute(
    "SELECT environment, board, strategy_type, weight, status, sample_count FROM strategy_skill_weight "
    "WHERE board='全部' ORDER BY strategy_type LIMIT 15"
).fetchall():
    print("  ", r)
print("--- L1 板块级样例 ---")
for r in c.execute(
    "SELECT environment, board, strategy_type, weight, status, sample_count FROM strategy_skill_weight "
    "WHERE board != '全部' ORDER BY sample_count DESC LIMIT 12"
).fetchall():
    print("  ", r)
c.close()
