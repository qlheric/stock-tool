"""DSH 亲验 v4：方向+环境闸门的样本外稳健性（时间对半切）

问题：v2/v3 的结论（低量能方向有 alpha、退潮空仓更好）是不是只在某一段行情成立？
做法：把 86 个调仓期按时间对半切成两段，各自独立计算；再按 2024-06~2025-06 / 2025-07~2026-09 切一次。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
COST = 0.002
REBAL = 5
TOPN = 20

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query("select ts_code,trade_date,close,pct_chg,vol,amount from kline_daily where trade_date>=? order by ts_code,trade_date", con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()

mk = k.groupby('trade_date').agg(n=('ts_code', 'size'),
                                 up=('r', lambda s: (s > 0).sum()),
                                 down=('r', lambda s: (s < 0).sum()),
                                 zt=('r', lambda s: (s >= 0.098).sum()),
                                 amt=('amount', 'sum')).reset_index()
mk['updown'] = mk['up'] / mk['down'].replace(0, np.nan)
mk['amt_chg'] = mk['amt'].pct_change()
mk['zt_prev'] = mk['zt'].shift(1)
def label(row):
    if row['updown'] < 0.25 and row['zt'] < 20: return '冰点'
    if row['zt'] > 80 and row['updown'] > 2: return '高潮'
    if row['updown'] < 0.5 or (row['zt_prev'] and row['zt'] < row['zt_prev'] and row['amt_chg'] < 0): return '退潮'
    return '复苏'
mk['env'] = mk.apply(label, axis=1)
env_map = dict(zip(mk['trade_date'], mk['env']))

dates = sorted(k['trade_date'].unique())
rebal = dates[60::REBAL]
def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

rows = []
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy', 'fwd5']].dropna()
    if len(snap) < 200: continue
    score = z(-snap['turn_proxy'])
    pick = snap.loc[score.nlargest(TOPN).index]
    rows.append(dict(date=d, env=env_map.get(d), net=pick['fwd5'].mean() - COST,
                     hit=(pick['fwd5'] > 0).mean(),
                     w=pick.loc[pick['fwd5'] > 0, 'fwd5'], l=-pick.loc[pick['fwd5'] <= 0, 'fwd5']))
df = pd.DataFrame(rows)
df['dt'] = pd.to_datetime(df['date'])

def stats(sub, label):
    if not len(sub):
        print('  %-22s （无期数）' % label); return
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    wr = 100 * len(allw) / (len(allw) + len(alll)) if (len(allw) + len(alll)) else float('nan')
    payoff = (allw.mean() / alll.mean()) if len(allw) and len(alll) and alll.mean() else float('nan')
    nav = np.cumprod(1 + sub['net'].values)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    print('  %-22s 期数 %3d | 胜率 %5.1f%% | 盈亏比 %5.2f | E(R)净 %+6.2f%% | 段内累计 %+7.1f%% | 回撤 %6.1f%%' % (
        label, len(sub), wr, payoff, 100 * sub['net'].mean(), 100 * (nav[-1] - 1), dd))

print('=== 时间对半切（全部出手 vs 退潮/冰点空仓）===')
mid = len(df) // 2
for name, sub in (('前半段', df.iloc[:mid]), ('后半段', df.iloc[mid:])):
    print('%s（%s ~ %s）:' % (name, sub['date'].iloc[0], sub['date'].iloc[-1]))
    stats(sub, '全部出手')
    stats(sub[~sub['env'].isin(['退潮', '冰点'])], '退潮/冰点空仓')

print('\n=== 按自然年切 ===')
for y, sub in df.groupby(df['dt'].dt.year):
    print('%d 年:' % y)
    stats(sub, '全部出手')
    stats(sub[~sub['env'].isin(['退潮', '冰点'])], '退潮/冰点空仓')
