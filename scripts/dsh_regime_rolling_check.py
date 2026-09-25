"""DSH 亲验 v8：滚动分位 vs 全样本分位（反前视自检）+ 用滚动口径重跑过滤裁决

问题：
  - Claude Code 的回测用**全样本分位**定四态（`daily['limit_up'].quantile(0.25/0.75)`）→ 实盘会前视；
  - 生产必须用**滚动分位**。但改口径后，"剔冰点/剔退潮"的结论还成立吗？本脚本回答。
步骤：
  1) 用 regime_service.rolling_regime_series 与 full_sample_regime_series 各算一遍四态，统计判定差异；
  2) 用**滚动口径**四态重跑过滤规则对比（D 低量能组合、周频、含 0.2% 成本）。
"""
import sqlite3, sys, os
import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.stdout.reconfigure(encoding='utf-8')
from app.services.regime_service import (DailyMarketStat, rolling_regime_series,
                                        full_sample_regime_series, position_scale)

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
COST = 0.002
REBAL = 5
TOPN = 20
WINDOW = 250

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

# 日频市场统计（与 regime_service 同口径：涨停阈值按板块）
k['lim'] = k['ts_code'].map(lambda ts: 19.5 if str(ts).startswith(('300', '301', '688')) else 9.8)
daily = k.groupby('trade_date').agg(limit_up=('pct_chg', lambda s: int((s >= k.loc[s.index, 'lim']).sum())),
                                    adv=('r', lambda s: int((s > 0).sum())),
                                    dec=('r', lambda s: int((s < 0).sum()))).reset_index()
stats = [DailyMarketStat(trade_date=r['trade_date'], limit_up=int(r['limit_up']), adv=int(r['adv']), dec=int(r['dec']))
         for _, r in daily.iterrows()]

roll = pd.DataFrame(rolling_regime_series(stats, window=WINDOW))
full = pd.DataFrame(full_sample_regime_series(stats))
merged = roll.merge(full, on='trade_date', suffixes=('_roll', '_full'))
both = merged.dropna(subset=['state_roll', 'state_full'])
diff = both[both['state_roll'] != both['state_full']]
print('=== ① 滚动 vs 全样本 分位口径差异（反前视自检）===')
print('  可比交易日：%d 天（滚动版前 60 日样本不足已排除）' % len(both))
print('  判定不同：%d 天（%.1f%%）' % (len(diff), 100 * len(diff) / max(1, len(both))))
print('  滚动版分布：', both['state_roll'].value_counts().to_dict())
print('  全样本分布：', both['state_full'].value_counts().to_dict())
print('  阈值：滚动末值 p25=%.0f/p75=%.0f ｜ 全样本 p25=%.0f/p75=%.0f' % (
    roll['p25'].dropna().iloc[-1], roll['p75'].dropna().iloc[-1], full['p25'].iloc[-1], full['p75'].iloc[-1]))

# ── ② 用滚动口径重跑过滤规则对比 ──
roll_state = dict(zip(roll['trade_date'], roll['state']))
dates = sorted(k['trade_date'].unique())
rebal = dates[60::REBAL]
def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

rows = []
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy', 'fwd5']].dropna()
    if len(snap) < 200: continue
    pick = snap.loc[z(-snap['turn_proxy']).nlargest(TOPN).index]
    rows.append(dict(date=d, state=roll_state.get(d, '未知'), net=float(pick['fwd5'].mean() - COST),
                     w=pick.loc[pick['fwd5'] > 0, 'fwd5'], l=-pick.loc[pick['fwd5'] <= 0, 'fwd5']))
df = pd.DataFrame(rows)
print('\n=== ② 滚动四态下的调仓日分布 ===', df['state'].value_counts().to_dict())

def summ(sub, label):
    if not len(sub):
        print('  %-26s （无期数）' % label); return None
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    tot = len(allw) + len(alll)
    wr = 100 * len(allw) / tot if tot else float('nan')
    po = allw.mean() / alll.mean() if len(allw) and len(alll) and alll.mean() else float('nan')
    nav = np.cumprod(1 + sub['net'].values)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    er = 100 * sub['net'].mean()
    print('  %-26s 期数 %3d | 胜率 %5.1f%% | 盈亏比 %5.2f | E(R)净 %+6.2f%% | 累计 %+7.1f%% | 回撤 %6.1f%%' % (
        label, len(sub), wr, po, er, 100 * (nav[-1] - 1), dd))
    return dict(n=len(sub), wr=wr, po=po, er=er, cum=100 * (nav[-1] - 1), dd=dd)

print('\n=== ③ 过滤规则对比（滚动口径，含 0.2% 成本）===')
res = {}
res['off 不过滤'] = summ(df, 'off 不过滤')
res['ice_only 只剔冰点'] = summ(df[df['state'] != '冰点'], 'ice_only 只剔冰点')
res['strict 剔冰点+退潮'] = summ(df[~df['state'].isin(['冰点', '退潮'])], 'strict 剔冰点+退潮')

print('\n=== ④ 裁决：滚动口径下 strict 是否仍优于 off ===')
a, b = res.get('off 不过滤'), res.get('strict 剔冰点+退潮')
if a and b:
    print('  E(R)：strict %+.2f%% vs off %+.2f%%  → %s' % (b['er'], a['er'], 'strict 更优 ✅' if b['er'] > a['er'] else 'off 更优 ⚠️'))
    print('  盈亏比：strict %.2f vs off %.2f' % (b['po'], a['po']))
    print('  回撤：strict %.1f%% vs off %.1f%%' % (b['dd'], a['dd']))
    print('  累计：strict %+.1f%% vs off %+.1f%%（strict 少出手 %d 期）' % (b['cum'], a['cum'], a['n'] - b['n']))
print('\n仓位系数核对：', {s: position_scale(s, 'strict') for s in ('冰点', '退潮', '复苏', '高潮', None)})
