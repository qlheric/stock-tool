# -*- coding: utf-8 -*-
"""中性化要素探针（DSH 派单 20260911-0100 第四件事的前置核对）。

只读生产库。如实核对：行业标签 / 市值代理 / valuation_daily 覆盖。
"""
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
con = sqlite3.connect(DB_RO, uri=True)
cur = con.cursor()


def cols(t):
    return [r[1] for r in cur.execute("pragma table_info(%s)" % t)]


for t in ('stock_basic', 'valuation_daily', 'kline_daily'):
    print('=== %s 列 ===' % t)
    print('  ', cols(t))

print('\n=== stock_basic 中性化要素实测 ===')
tot = cur.execute("select count(*) from stock_basic").fetchone()[0]
print('  总行数', tot)
for c in ('industry', 'float_share', 'total_share', 'market', 'list_date', 'area'):
    if c not in cols('stock_basic'):
        print('  %-14s 列不存在' % c)
        continue
    nz = cur.execute(
        "select count(*) from stock_basic where %s is not null and %s != '' and %s != 0" % (c, c, c)
    ).fetchone()[0]
    print('  %-14s 非空非零 %5d / %d' % (c, nz, tot))

print('\n=== stock_basic.industry 取值分布（前 10）===')
for r in cur.execute("select industry, count(*) from stock_basic group by industry order by 2 desc limit 10"):
    print('  ', r)

print('\n=== valuation_daily 覆盖 ===')
if 'valuation_daily' in [r[0] for r in cur.execute(
        "select name from sqlite_master where type='table'")]:
    print('  ', cur.execute("select min(trade_date), max(trade_date), count(*), count(distinct ts_code), "
                            "count(distinct trade_date) from valuation_daily").fetchone())
    vc = cols('valuation_daily')
    print('  列含 pb/pe:', [c for c in vc if 'pb' in c.lower() or 'pe' in c.lower() or 'ps' in c.lower()])
    for c in [c for c in vc if c.lower() in ('pb', 'pe', 'pe_ttm', 'pb_mrq', 'ps', 'ps_ttm', 'dv_ratio', 'total_mv', 'circ_mv')]:
        n = cur.execute("select count(*) from valuation_daily where %s is not null" % c).fetchone()[0]
        print('  %-10s 非空 %d' % (c, n))
    print('  逐年覆盖:')
    for r in cur.execute("select substr(trade_date,1,4) y, count(*) n, count(distinct ts_code) c "
                         "from valuation_daily group by y order by y"):
        print('    %s: %8d 行 / %5d 只' % r)
    print('  样本行:', cur.execute("select * from valuation_daily limit 2").fetchall())
else:
    print('  表不存在')

print('\n=== kline_daily.amount 覆盖（市值代理备选）===')
print('  ', cur.execute("select count(*) from kline_daily where amount is not null and amount > 0").fetchone())

con.close()
print('\n探针2 done。')
