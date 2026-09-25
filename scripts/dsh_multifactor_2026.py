"""DSH 亲验 v5：多因子组合在"薄 alpha 的 2026"是否还站得住？

背景：单因子（低量能）E(R) 从 2025 的 +1.61%/期 衰减到 2026 的 +0.22%/期。
问题：换成"多因子组合 + 环境闸门"能不能在 2026 段保住 盈亏比>1.4 与 E(R)>0.3%/周？

因子（全部可用现有数据算出，t 日及之前信息）：
  turn_proxy  相对成交量（vol/60日均量）        预期负向
  volstab     量稳度 = std(vol,60)/mean(vol,60)  预期负向（文献：量稳优于量小）
  ret5/ret20  短期/中期反转                      预期负向
  amp20       20日均振幅                         预期负向
  amt_rel     相对成交额                         预期负向
  pb          市净率                             预期弱负
组合方式：等权 z-score（各因子先取"越大越好"方向），环境闸门=退潮/冰点空仓。
评估：分年给出 胜率/盈亏比/E(R)净/累计/回撤；重点看 2026。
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

k = pd.read_sql_query("select ts_code,trade_date,close,high,low,pct_chg,vol,amount from kline_daily where trade_date>=? order by ts_code,trade_date", con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['ret5'] = k['cp'] / gc.shift(5) - 1
k['ret20'] = k['cp'] / gc.shift(20) - 1
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['vmean'] = g['vol'].transform(lambda s: s.rolling(60).mean())
k['vstd'] = g['vol'].transform(lambda s: s.rolling(60).std(ddof=0))
k['volstab'] = k['vstd'] / k['vmean']
k['amp20'] = g.apply(lambda d: ((d['high'] - d['low']) / d['close'].shift(1)).rolling(20).mean(), include_groups=False).reset_index(level=0, drop=True).sort_index()
k['amt20'] = g['amount'].transform(lambda s: s.rolling(20).mean())
k['amt_rel'] = k['amount'] / k['amt20']
k['hist_days'] = g.cumcount()

v = pd.read_sql_query("select ts_code,trade_date,value from valuation_daily where trade_date>=? and indicator='pb'", con, params=(START,))
v = v[v['ts_code'].isin(keep)].rename(columns={'value': 'pb'})
k = k.merge(v, on=['ts_code', 'trade_date'], how='left')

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

CAND = {
    'T 低量能': ['turn_proxy'],
    'S 量稳': ['volstab'],
    'R 短反转': ['ret5'],
    'M 中反转': ['ret20'],
    'A 低振幅': ['amp20'],
    'AR 成交额收敛': ['amt_rel'],
    'PB 低估值': ['pb'],
    'TS 量能+量稳': ['turn_proxy', 'volstab'],
    'TSR 量能+量稳+短反转': ['turn_proxy', 'volstab', 'ret5'],
    'TSRMA 全量价五因子': ['turn_proxy', 'volstab', 'ret5', 'ret20', 'amp20'],
    # 跨族组合（价值族 × 量价族）——2026 段量价族集体失效、只有 PB 活着，故试跨族
    'PT 低估值+低量能': ['pb', 'turn_proxy'],
    'PTS 低估值+低量能+量稳': ['pb', 'turn_proxy', 'volstab'],
    'PM 低估值+中反转': ['pb', 'ret20'],
    'PA 低估值+低振幅': ['pb', 'amp20'],
    'PTSR 低估值+三量价': ['pb', 'turn_proxy', 'volstab', 'ret5'],
}
# 负向因子（越小越好）→ 取 z(-x)；pb 亦负向
def score_of(snap, facs):
    z = pd.Series(0.0, index=snap.index)
    for f in facs:
        s = -snap[f]
        sd = s.std(ddof=0)
        z = z + ((s - s.mean()) / sd if sd else s * 0)
    return z / len(facs)

frames = {}
for name, facs in CAND.items():
    rows = []
    for d in rebal:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'fwd5'] + facs].dropna()
        if len(snap) < 200: continue
        sc = score_of(snap, facs)
        pick = snap.loc[sc.nlargest(TOPN).index]
        rows.append(dict(date=d, env=env_map.get(d), net=pick['fwd5'].mean() - COST,
                         w=pick.loc[pick['fwd5'] > 0, 'fwd5'], l=-pick.loc[pick['fwd5'] <= 0, 'fwd5']))
    frames[name] = pd.DataFrame(rows)

def summarize(df, label, gate=True, year=None):
    sub = df.copy()
    if gate:
        sub = sub[~sub['env'].isin(['退潮', '冰点'])]
    if year:
        sub = sub[pd.to_datetime(sub['date']).dt.year == year]
    if not len(sub): return None
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    tot = len(allw) + len(alll)
    wr = 100 * len(allw) / tot if tot else float('nan')
    po = allw.mean() / alll.mean() if len(allw) and len(alll) and alll.mean() else float('nan')
    nav = np.cumprod(1 + sub['net'].values)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    return dict(periods=len(sub), wr=wr, payoff=po, er=100 * sub['net'].mean(),
                cum=100 * (nav[-1] - 1), dd=dd)

print('=== 分年 × 因子/组合（含环境闸门，成本后）===')
print('%-22s %-6s %5s %7s %7s %9s %9s %8s' % ('组合', '年份', '期数', '胜率%', '盈亏比', 'E(R)净%', '段累计%', '回撤%'))
best = []
for name in CAND:
    for y in (2025, 2026):
        r = summarize(frames[name], name, gate=True, year=y)
        if r:
            print('%-22s %-6d %5d %7.1f %7.2f %9.2f %9.1f %8.1f' % (
                name, y, r['periods'], r['wr'], r['payoff'], r['er'], r['cum'], r['dd']))
            if y == 2026:
                best.append((name, r))
print('\n=== 2026 段排序（按 E(R) 净）===')
for name, r in sorted(best, key=lambda x: -x[1]['er']):
    flag = '✅' if (r['payoff'] > 1.4 and r['er'] > 0.3) else ''
    print('  %-22s E(R)净 %+6.2f%%  盈亏比 %.2f  胜率 %.1f%%  累计 %+6.1f%%  回撤 %.1f%% %s' % (
        name, r['er'], r['payoff'], r['wr'], r['cum'], r['dd'], flag))
