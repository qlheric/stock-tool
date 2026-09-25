# -*- coding: utf-8 -*-
"""情绪代理序列 v0（DSH 派单 20260910-2335 §3.4）：用全A日线自建情绪序列，
补 emotion_daily 只有 29 行的缺口。只读生产库，打印单日真实输出作证据。

代理口径（可复算，写清阈值）：
  涨停/跌停家数 = 当日 pct_chg 达涨跌停阈值（分板：主板±9.8%、创业板/科创板±19.5%、北交所排除）
  涨跌家数比 = 上涨家数 / 下跌家数；成交额环比 = 今日全A成交额 / 前一日
"""
import sqlite3, sys
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2026-07-01'
D = '2026-09-10'

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)

basic = pd.read_sql_query("select ts_code, name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'].tolist()

k = pd.read_sql_query(
    "select ts_code, trade_date, pct_chg, amount from kline_daily where trade_date >= ? order by ts_code, trade_date",
    con, params=(START,))
k = k[k['ts_code'].isin(keep)]

def limit_pct(ts):
    if ts.startswith(('300', '301', '688')):   # 创业板/科创板
        return 19.5
    return 9.8                                 # 主板

k['limit'] = k['ts_code'].map(limit_pct)

day = k[k['trade_date'] == D].copy()
up = day[day['pct_chg'] >= day['limit']]
down = day[day['pct_chg'] <= -day['limit']]
up_home = len(up); down_home = len(down)
adv = (day['pct_chg'] > 0).sum(); dec = (day['pct_chg'] < 0).sum()
amt_today = day['amount'].sum()
prev = k[k['trade_date'] < D].groupby('trade_date')['amount'].sum()
amt_prev = prev.iloc[-1] if len(prev) else float('nan')

print('=== 情绪代理序列 v0 · %s 真实输出 ===' % D)
print('涨停家数：%d（阈值主板 9.8%% / 创科 19.5%%）' % up_home)
print('跌停家数：%d' % down_home)
print('上涨家数：%d / 下跌家数：%d → 涨跌家数比 = %.2f' % (adv, dec, adv / max(dec, 1)))
print('全A成交额：%.0f 亿 / 前一日 %.0f 亿 → 环比 %.2f%%' % (
    amt_today / 1e8, amt_prev / 1e8, (amt_today / amt_prev - 1) * 100 if amt_prev else float('nan')))
print('（前一日 = %s）' % prev.index[-1] if len(prev) else '')
con.close()
