"""DSH 亲验 v3：环境分层回测 —— "退潮期该不该空仓？"

在上一步（方向对照组合回测）基础上，用**自建情绪代理**给每个调仓日打环境标签，看：
  1) 低量能组合 D 在各环境下的 胜率/盈亏比/E(R)；
  2) 加"环境闸门"（退潮/冰点空仓）后，2 年累计与最大回撤的变化。
环境标签（自建，不用只有 29 行的 emotion_daily）：
  - 涨停家数占比、跌停家数占比（阈值：主板 9.8% / 创科 19.5%，与 Claude Code 的 emotion_proxy_v0 一致）
  - 涨跌家数比、全A成交额环比
  - 四态简化判据：
      退潮   = 涨跌家数比 < 0.5 或 (涨停家数 ↓ 且 成交额环比 < 0)
      冰点   = 涨跌家数比 < 0.25 且 涨停家数 < 20
      高潮   = 涨停家数 > 80 且 涨跌家数比 > 2
      其他   = 复苏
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
k['ret20'] = k['cp'] / gc.shift(20) - 1
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()

# ---- 市场级情绪代理（按日聚合）----
mk = k.groupby('trade_date').agg(
    n=('ts_code', 'size'),
    up=('r', lambda s: (s > 0).sum()),
    down=('r', lambda s: (s < 0).sum()),
    zt=('r', lambda s: (s >= 0.098).sum()),
    dt=('r', lambda s: (s <= -0.098).sum()),
    amt=('amount', 'sum'),
).reset_index()
mk['updown'] = mk['up'] / mk['down'].replace(0, np.nan)
mk['amt_chg'] = mk['amt'].pct_change()
mk['zt_prev'] = mk['zt'].shift(1)

def label(row):
    if row['updown'] < 0.25 and row['zt'] < 20:
        return '冰点'
    if row['zt'] > 80 and row['updown'] > 2:
        return '高潮'
    if row['updown'] < 0.5 or (row['zt_prev'] and row['zt'] < row['zt_prev'] and row['amt_chg'] < 0):
        return '退潮'
    return '复苏'

mk['env'] = mk.apply(label, axis=1)
env_map = dict(zip(mk['trade_date'], mk['env']))
print('== 环境分布（全样本交易日）==')
print(mk['env'].value_counts().to_string())

dates = sorted(k['trade_date'].unique())
rebal = dates[60::REBAL]

def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

rows = []
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy', 'fwd5']].dropna()
    if len(snap) < 200:
        continue
    score = z(-snap['turn_proxy'])
    pick = snap.loc[score.nlargest(TOPN).index]
    rows.append(dict(date=d, env=env_map.get(d, '未知'), gross=pick['fwd5'].mean(),
                     hit=(pick['fwd5'] > 0).mean(), n=len(pick),
                     win_sum=pick.loc[pick['fwd5'] > 0, 'fwd5'].sum(), win_n=(pick['fwd5'] > 0).sum(),
                     loss_sum=(-pick.loc[pick['fwd5'] <= 0, 'fwd5']).sum(), loss_n=(pick['fwd5'] <= 0).sum()))
df = pd.DataFrame(rows)
df['net'] = df['gross'] - COST

print('\n== 低量能组合 D：分环境表现（周频、每期 %d 只、成本后）==' % TOPN)
print('%-6s %4s %7s %8s %9s %9s' % ('环境', '期数', '胜率%', '盈亏比', 'E(R)净%', '期胜率%'))
for env, sub in df.groupby('env'):
    tot = sub['win_n'].sum() + sub['loss_n'].sum()
    aw = sub['win_sum'].sum() / sub['win_n'].sum() if sub['win_n'].sum() else np.nan
    al = sub['loss_sum'].sum() / sub['loss_n'].sum() if sub['loss_n'].sum() else np.nan
    print('%-6s %4d %7.1f %8.2f %9.2f %9.1f' % (
        env, len(sub), 100 * sub['win_n'].sum() / tot if tot else np.nan,
        (aw / al) if al and not np.isnan(al) else np.nan,
        100 * sub['net'].mean(), 100 * (sub['net'] > 0).mean()))

def curve(series):
    nav = np.cumprod(1 + series.values)
    return 100 * (nav[-1] - 1), 100 * (nav / np.maximum.accumulate(nav) - 1).min()

c_all = curve(df['net'])
gate = df[~df['env'].isin(['退潮', '冰点'])]
c_gate = curve(gate['net'])
print('\n== 环境闸门对比（同一起止区间）==')
print('  全时段出手      ：累计 %+.1f%%  最大回撤 %.1f%%  （%d 期）' % (c_all[0], c_all[1], len(df)))
print('  退潮/冰点空仓   ：累计 %+.1f%%  最大回撤 %.1f%%  （%d 期，空仓 %d 期）' % (
    c_gate[0], c_gate[1], len(gate), len(df) - len(gate)))
