# -*- coding: utf-8 -*-
"""前置排查探针 3：adj_factor 家底（后复权红线前提是否成立）。只读。"""
import sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')
con = sqlite3.connect('file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro', uri=True)
c = con.cursor()
def q(sql, p=()):
    c.execute(sql, p); return c.fetchall()
print('kline_daily 是否有 adj_factor 列:', [r[1] for r in q("pragma table_info(kline_daily)")])
try:
    print('adj_factor 统计: 总行/非空/非1.0/最小/最大 =',
          q("select count(*), count(adj_factor), sum(case when adj_factor<>1.0 then 1 else 0 end), min(adj_factor), max(adj_factor) from kline_daily"))
    print('非1.0 的样本:')
    for r in q("select ts_code,trade_date,adj_factor,close from kline_daily where adj_factor<>1.0 limit 5"):
        print('   ', r)
except Exception as e:
    print('ERR', e)
con.close()
