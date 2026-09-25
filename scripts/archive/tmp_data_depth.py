import sqlite3, sys

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

print('== kline_daily 结构 ==')
print([d[1] for d in c.execute('PRAGMA table_info(kline_daily)')])
print('== kline_daily 覆盖 ==')
r = c.execute('select min(trade_date), max(trade_date), count(*) n, count(distinct ts_code) codes from kline_daily').fetchone()
print('  范围 %s ~ %s | 行数 %s | 股票数 %s' % (r[0], r[1], r[2], r[3]))
print('== 按年统计 ==')
for x in c.execute("select substr(trade_date,1,4) y, count(*) n, count(distinct trade_date) days from kline_daily group by y order by y"):
    print('  ', x['y'], '行', x['n'], '交易日', x['days'])
print('== 其它可用数据 ==')
for t in ('stock_basic', 'daily_basic' if True else '', 'market_daily', 'emotion_daily', 'valuation_daily', 'concept_daily'):
    if not t:
        continue
    try:
        cols = [d[1] for d in c.execute('PRAGMA table_info(%s)' % t)]
        n = c.execute('select count(*) from %s' % t).fetchone()[0]
        rng = ''
        for cand in ('trade_date', 'date'):
            if cand in cols:
                rng = str(c.execute('select min(%s), max(%s) from %s' % (cand, cand, t)).fetchone()[:])
                break
        print('  %-16s 行=%s 列=%s %s' % (t, n, ','.join(cols[:12]), rng))
    except Exception as e:
        print('  %-16s ERR %s' % (t, e))
