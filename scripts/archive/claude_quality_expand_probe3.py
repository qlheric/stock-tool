# -*- coding: utf-8 -*-
"""valuation_daily 长表口径 + 2026-09-08 缺陷日复核（DSH 派单 20260911-0100 前置）。

只读生产库。
"""
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
con = sqlite3.connect(DB_RO, uri=True)
cur = con.cursor()

print('=== valuation_daily indicator 种类 ===')
for r in cur.execute("select indicator, count(*) n, count(distinct ts_code) c, "
                     "min(trade_date), max(trade_date) from valuation_daily "
                     "group by indicator order by n desc"):
    print('  %-12s %8d 行 / %5d 只 / %s ~ %s' % r)

print('\n=== valuation_daily 逐月覆盖（判断是否每日/月末齐备）===')
for r in cur.execute("select substr(trade_date,1,7) ym, count(distinct trade_date) d, "
                     "count(distinct ts_code) c from valuation_daily group by ym order by ym"):
    print('  %s: %2d 日 / %5d 只' % r)

print('\n=== pb / pe_ttm 非空率（分年）===')
for ind in ('pb', 'pe_ttm', 'pe', 'ps_ttm', 'total_mv'):
    n = cur.execute("select count(*) from valuation_daily where indicator = ?", (ind,)).fetchone()[0]
    print('  %-10s 存在 %d 行' % (ind, n))

print('\n=== 双源交叉：valuation_daily 与 kline_daily 日期集合是否一致（近 10 日）===')
for r in cur.execute(
        "select trade_date, (select count(distinct ts_code) from valuation_daily v where v.trade_date=k.trade_date), "
        "count(distinct ts_code) from kline_daily k where trade_date >= '2026-08-25' "
        "group by trade_date order by trade_date"):
    print('  %s  valuation=%s  kline=%s' % r)

print('\n=== 2026-09-08 缺陷日复核（pre_close/pct_chg 缺失）===')
for r in cur.execute(
        "select trade_date, count(*) n, sum(case when pre_close is null then 1 else 0 end) pc_null, "
        "sum(case when pct_chg is null then 1 else 0 end) pct_null from kline_daily "
        "where trade_date in ('2026-09-05','2026-09-08','2026-09-09','2026-09-10') "
        "group by trade_date order by trade_date"):
    print('  %s  n=%d  pre_close_null=%d  pct_chg_null=%d' % r)

print('\n=== kline_daily 逐日 pre_close 缺失 >1% 的交易日 ===')
for r in cur.execute(
        "select trade_date, count(*) n, sum(case when pre_close is null then 1 else 0 end) nn "
        "from kline_daily group by trade_date having nn*1.0/n > 0.01 order by trade_date"):
    print('  ', r)

con.close()
print('\n探针3 done。')
