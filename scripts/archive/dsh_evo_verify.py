# -*- coding: utf-8 -*-
"""进化补跑后的内容核验（只读）"""
import sqlite3

con = sqlite3.connect("file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro", uri=True)
c = con.cursor()
T, Y = "2026-09-24", "2026-09-23"

cols = [r[1] for r in c.execute("PRAGMA table_info(evolution_round)")]
print("evolution_round 列 =", cols)
print("\n最近 2 轮：")
for r in c.execute("SELECT * FROM evolution_round ORDER BY id DESC LIMIT 2"):
    print("  ", dict(zip(cols, r)))

print("\n今日 strategy_evolution 按策略分布：")
tot = 0
for s, n in c.execute("SELECT strategy, count(*) FROM strategy_evolution WHERE trade_date=? GROUP BY strategy ORDER BY 2 DESC", (T,)):
    print("   {:<24s} {}".format(s, n))
    tot += n
print("   合计 =", tot)

print("\n今日 vs 昨日：")
for t, d, label in (("kline_daily", "trade_date", "K线"),
                    ("indicator_daily", "trade_date", "指标"),
                    ("strategy_evolution", "trade_date", "进化")):
    a = c.execute("SELECT count(*) FROM {} WHERE {}=?".format(t, d), (T,)).fetchone()[0]
    b = c.execute("SELECT count(*) FROM {} WHERE {}=?".format(t, d), (Y,)).fetchone()[0]
    print("   {:<6s} 今日={:<6d} 昨日={:<6d} 差={}".format(label, a, b, a - b))
con.close()
