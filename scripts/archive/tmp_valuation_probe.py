import sqlite3, sys

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

print('== valuation_daily 的 indicator 种类与覆盖 ==')
for r in c.execute("""select indicator, count(*) n, count(distinct ts_code) codes,
                             min(trade_date) mn, max(trade_date) mx
                      from valuation_daily group by indicator order by n desc limit 30"""):
    print('  %-22s 行=%-9d 股票=%-5d %s ~ %s' % (r['indicator'], r['n'], r['codes'], r['mn'], r['mx']))

print('\n== 2026-09-10 样本值（看单位）==')
for r in c.execute("""select indicator, value from valuation_daily
                      where trade_date='2026-09-10' and ts_code in ('600000.SH','000001.SZ')
                      order by ts_code, indicator"""):
    print('  ', r['indicator'], '=', r['value'])
