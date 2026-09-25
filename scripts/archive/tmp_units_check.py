import sqlite3, sys

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

print('== kline_daily 样本（看单位量级）==')
for r in c.execute("select ts_code,trade_date,close,pre_close,pct_chg,vol,amount,adj_factor from kline_daily where trade_date='2026-09-10' limit 5"):
    print(' ', dict(r))

print('\n== stock_basic 样本（share 单位）==')
for r in c.execute("select ts_code,name,industry,market,total_share,float_share,list_date from stock_basic limit 5"):
    print(' ', dict(r))

print('\n== 市场整体量级 ==')
r = c.execute("select avg(vol) av, avg(amount) aa, avg(close) ac, count(*) n from kline_daily where trade_date='2026-09-10'").fetchone()
print('  平均 vol=%.0f | 平均 amount=%.0f | 平均 close=%.2f | n=%d' % (r['av'], r['aa'], r['ac'], r['n']))
r = c.execute("select avg(float_share) f, avg(total_share) t from stock_basic where is_active=1").fetchone()
print('  平均 float_share=%.3e | total_share=%.3e' % (r['f'], r['t']))
r = c.execute("select count(distinct trade_date) from kline_daily where trade_date>='2024-01-01'").fetchone()
print('  2024 起交易日数 =', r[0])
r = c.execute("select count(*) from kline_daily where trade_date>='2024-06-01'").fetchone()
print('  2024-06-01 起行数 =', r[0])
