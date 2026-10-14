# -*- coding: utf-8 -*-
"""扩池核对探针（DSH 派单 20260911-0100 第一件事）。

只读生产库，核对 financial_factor 扩池后的覆盖/行数/ann_date 范围/因子非空率。
不做任何推断，只打印事实。
"""
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
FACTORS = ("roe", "grossprofit_margin", "netprofit_margin", "dt_netprofit_yoy", "debt_to_assets")

con = sqlite3.connect(DB_RO, uri=True)
cur = con.cursor()

print('=== 1) financial_factor 总量 ===')
for q, label in [
    ("select count(*) from financial_factor", '总行数'),
    ("select count(distinct ts_code) from financial_factor", '覆盖 ts_code 数'),
    ("select count(distinct end_date) from financial_factor", '报告期数(distinct end_date)'),
    ("select min(ann_date), max(ann_date) from financial_factor", 'ann_date 范围'),
    ("select min(end_date), max(end_date) from financial_factor", 'end_date 范围'),
    ("select count(*) from financial_factor where ann_date is null or ann_date = ''", 'ann_date 空行'),
    ("select count(*) from financial_factor where comp_type = 1", 'comp_type=1 行'),
]:
    print('  %-28s %s' % (label, cur.execute(q).fetchone()))

print('\n=== 2) 因子非空率（全表 / comp_type=1）===')
print('  %-22s %10s %10s %10s' % ('factor', '非空(全)', '非空(ct1)', '非空率(全)'))
tot = cur.execute("select count(*) from financial_factor").fetchone()[0]
tot1 = cur.execute("select count(*) from financial_factor where comp_type = 1").fetchone()[0]
for f in FACTORS:
    a = cur.execute("select count(*) from financial_factor where %s is not null" % f).fetchone()[0]
    b = cur.execute("select count(*) from financial_factor where %s is not null and comp_type = 1" % f).fetchone()[0]
    print('  %-22s %10d %10d %9.1f%%' % (f, a, b, a / tot * 100))

print('\n=== 3) ann_date 逐年分布（用于回放窗口规划）===')
for y, n, c in cur.execute(
        "select substr(ann_date,1,4) y, count(*), count(distinct ts_code) "
        "from financial_factor where ann_date is not null and ann_date != '' "
        "group by y order by y"):
    print('  %s: %6d 行 / %5d 只' % (y, n, c))

print('\n=== 4) 每只股票报告期数分布（判断历史深度）===')
rows = cur.execute(
    "select n, count(*) from (select ts_code, count(distinct end_date) n "
    "from financial_factor group by ts_code) group by n order by n").fetchall()
for n, c in rows:
    print('  %2d 个报告期: %5d 只' % (n, c))

print('\n=== 5) 最早 ann_date 的 5 只（回放起点可行性）===')
for r in cur.execute(
        "select ts_code, min(ann_date), max(ann_date), count(*) "
        "from financial_factor group by ts_code order by min(ann_date) limit 5"):
    print('  ', r)

print('\n=== 6) kline_daily 覆盖（回放起点/终点）===')
print('  ', cur.execute("select min(trade_date), max(trade_date), count(distinct trade_date), "
                        "count(distinct ts_code) from kline_daily").fetchone())

con.close()
print('\n探针 done。')
