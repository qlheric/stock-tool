# -*- coding: utf-8 -*-
"""诊断: 板块组样本分布（确认 L1=0 是样本碎而非 bug）"""
import json
import sqlite3

conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = conn.cursor()
rows = cur.execute(
    "SELECT ts_code, environment, strategy_type, factors, pct_3d FROM strategy_evolution WHERE pct_3d IS NOT NULL"
).fetchall()
print("总回填样本:", len(rows))

# 复刻 run_evolution_round 的板块归属（简化：非 morning/industry 用 StockBoard）
board_of = {}
for sym, bd in cur.execute("SELECT symbol, board FROM stock_board").fetchall():
    board_of[sym] = bd

groups = {}
for ts_code, env, stype, factors, _ in rows:
    env = env or "全部"
    code6 = ts_code.split(".")[0]
    if stype == "industry":
        try:
            bd = json.loads(factors or "{}").get("industry", "全部")
        except Exception:
            bd = "全部"
    elif stype == "morning":
        dims = {}
        try:
            dims = json.loads(factors or "{}").get("morning_dims", {})
        except Exception:
            dims = {}
        bd = f"morning_dim:{list(dims.keys())[0]}" if dims else "全部"
    else:
        bd = board_of.get(code6, "未分类")
    key = (env, bd, stype)
    groups.setdefault(key, []).append(1)

ge10 = {k: len(v) for k, v in groups.items() if len(v) >= 10 and k[1] not in ("全部",) and not k[1].startswith("morning_dim:")}
print("板块级组总数:", sum(1 for k in groups if k[1] not in ("全部",) and not k[1].startswith("morning_dim:")))
print("样本>=10 的板块级组:", len(ge10))
for k, n in sorted(ge10.items(), key=lambda x: -x[1])[:10]:
    print("  ", k, n)
conn.close()
