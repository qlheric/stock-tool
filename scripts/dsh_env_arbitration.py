"""DSH 亲验 v7：环境定义口径裁决（DSH 口径 vs Claude Code 口径）

分歧：
  - DSH v3 口径（涨跌家数比<0.5 或 涨停家数下降+成交额环比负 → 退潮）把 41% 的天数判为退潮；
    → 结论："退潮/冰点空仓"累计 +119.3%、回撤 −15.2%（优于不空仓 +105.9%/−24.2%）
  - Claude Code 口径（涨停家数分位 p25/p75 + 涨跌家数比，序列分位校准）→ 冰点 16 期/退潮 23 期/复苏 31/高潮 16；
    → 结论："退潮 E(R) 仍 +0.46%，不该空仓；剔除后累计反而降到 87.1%"

本脚本：统一用 **Claude Code 的分位口径** 重算四态，并对同一组合（D 低量能）比较四种过滤规则的
        期数 / 胜率 / 盈亏比 / E(R)净 / 累计 / 最大回撤，给出裁决。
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

# ── 情绪四态：完全采用 Claude Code 的口径（分位校准）──
k['limit'] = k['ts_code'].map(lambda ts: 19.5 if ts.startswith(('300', '301', '688')) else 9.8)
k['is_lu'] = k['pct_chg'] >= k['limit']
daily = k.groupby('trade_date').agg(limit_up=('is_lu', 'sum'),
                                    adv=('r', lambda s: (s > 0).sum()),
                                    dec=('r', lambda s: (s < 0).sum())).reset_index()
daily['adv_dec'] = daily['adv'] / daily['dec'].replace(0, 1)
p25 = daily['limit_up'].quantile(0.25)
p75 = daily['limit_up'].quantile(0.75)
def state_of(row):
    if row['adv_dec'] >= 1.0:
        return '高潮' if row['limit_up'] >= p75 else '复苏'
    return '冰点' if row['limit_up'] < p25 else '退潮'
daily['state'] = daily.apply(state_of, axis=1)
state_by_date = dict(zip(daily['trade_date'], daily['state']))
print('四态阈值：涨停家数 p25=%.0f / p75=%.0f' % (p25, p75))
print('全样本分布：', daily['state'].value_counts().to_dict())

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
    rows.append(dict(date=d, state=state_by_date.get(d, '未知'), net=float(pick['fwd5'].mean() - COST),
                     w=pick.loc[pick['fwd5'] > 0, 'fwd5'], l=-pick.loc[pick['fwd5'] <= 0, 'fwd5']))
df = pd.DataFrame(rows)
print('\n调仓日环境分布：', df['state'].value_counts().to_dict())

def summ(sub, label):
    if not len(sub):
        print('  %-22s （无期数）' % label); return None
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    tot = len(allw) + len(alll)
    wr = 100 * len(allw) / tot if tot else float('nan')
    po = allw.mean() / alll.mean() if len(allw) and len(alll) and alll.mean() else float('nan')
    nav = np.cumprod(1 + sub['net'].values)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    er = 100 * sub['net'].mean()
    print('  %-22s 期数 %3d | 胜率 %5.1f%% | 盈亏比 %5.2f | E(R)净 %+6.2f%% | 累计 %+7.1f%% | 回撤 %6.1f%%' % (
        label, len(sub), wr, po, er, 100 * (nav[-1] - 1), dd))
    return dict(n=len(sub), er=er, cum=100 * (nav[-1] - 1), dd=dd)

print('\n=== 分环境明细（D 低量能，持有 5 日、无退出规则）===')
for st in ('冰点', '退潮', '复苏', '高潮'):
    summ(df[df['state'] == st], st)

print('\n=== 过滤规则对比（裁决）===')
r = {}
r['A 不过滤'] = summ(df, 'A 不过滤（全部出手）')
r['B 剔冰点'] = summ(df[df['state'] != '冰点'], 'B 剔冰点')
r['C 剔退潮'] = summ(df[df['state'] != '退潮'], 'C 剔退潮')
r['D 剔冰点+退潮'] = summ(df[~df['state'].isin(['冰点', '退潮'])], 'D 剔冰点+退潮（DSH 原结论）')
r['E 只做复苏+高潮'] = summ(df[df['state'].isin(['复苏', '高潮'])], 'E 只做复苏/高潮')

print('\n=== 裁决 ===')
best = max((k2 for k2, v in r.items() if v), key=lambda k2: r[k2]['er'])
print('  按 E(R)/期 最高：%s（%+.2f%%/期）' % (best, r[best]['er']))
w = max((k2 for k2, v in r.items() if v), key=lambda k2: r[k2]['cum'])
print('  按累计最高：%s（%+.1f%%）' % (w, r[w]['cum']))
d = min((k2 for k2, v in r.items() if v), key=lambda k2: r[k2]['dd'])
print('  按回撤最小：%s（%.1f%%）' % (d, r[d]['dd']))
print('  → 分歧原因：DSH v3 的"退潮"判据（涨跌比<0.5 或 量缩+涨停减少）覆盖了 41% 天数，把"普通弱势日"也算进退潮；')
print('    Claude Code 的分位口径（涨停家数 p25/p75）只把约 %d/%d 天判为退潮，更贴合"退潮=情绪冰点区"的本意。' % (
    (daily['state'] == '退潮').sum(), len(daily)))
