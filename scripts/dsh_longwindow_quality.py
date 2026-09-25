"""DSH 亲验 v6：长线窗口（20 日）+ 财务质量/价值因子（补 v5 只测 5 日窗口的缺口）

动机：v2~v5 全用 5 日前向收益；但"长线客"目标线是 1–3 个月持有。
      外部证据（2026 A股）说长期有效族 = 低波动/质量/价值/红利/现金流，而量价反转族在 2026 失效。
      故本脚本测 20 日窗口下：
        - 价值：pb / pe_ttm（valuation_daily）
        - 质量：roe / grossprofit_margin / netprofit_margin / dt_netprofit_yoy / debt_to_assets（financial_factor，按 ann_date 对齐防前视）
        - 量价对照：turn_proxy / volstab / ret20 / amp20
      调仓周期 20 个交易日；含 0.2% 成本；分年（2025 / 2026）输出。
前视安全要点：财务数据用 **ann_date <= 调仓日** 的最新一期（不是 end_date！）。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
COST = 0.002
REBAL = 20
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
k['ret20'] = k['cp'] / gc.shift(20) - 1
k['fwd20'] = gc.shift(-20) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['volstab'] = g['vol'].transform(lambda s: s.rolling(60).std(ddof=0)) / g['vol'].transform(lambda s: s.rolling(60).mean())
k['amp20'] = g.apply(lambda d: ((d['high'] - d['low']) / d['close'].shift(1)).rolling(20).mean(), include_groups=False).reset_index(level=0, drop=True).sort_index()
k['hist_days'] = g.cumcount()

# 估值
v = pd.read_sql_query("select ts_code,trade_date,indicator,value from valuation_daily where trade_date>=? and indicator in ('pb','pe_ttm')", con, params=(START,))
v = v[v['ts_code'].isin(keep)].pivot_table(index=['ts_code', 'trade_date'], columns='indicator', values='value').reset_index()
k = k.merge(v, on=['ts_code', 'trade_date'], how='left')

# 财务（按 ann_date 对齐，防前视）
fin = pd.read_sql_query("select ts_code,ann_date,roe,grossprofit_margin,netprofit_margin,dt_netprofit_yoy,debt_to_assets from financial_factor where ann_date is not null and ann_date<>''", con)
fin = fin[fin['ts_code'].isin(keep)]
fin['ann_date'] = pd.to_datetime(fin['ann_date'], errors='coerce')
fin = fin.dropna(subset=['ann_date']).sort_values(['ts_code', 'ann_date'])
print('财务因子行数 %d，股票 %d，ann_date %s ~ %s' % (
    len(fin), fin['ts_code'].nunique(), fin['ann_date'].min().date(), fin['ann_date'].max().date()))

dates = sorted(k['trade_date'].unique())
rebal = dates[80::REBAL]
print('调仓日 %d 个（每 %d 交易日）：%s ~ %s' % (len(rebal), REBAL, rebal[0], rebal[-1]))

# 市场环境（复用 v3 口径）
mk = k.groupby('trade_date').agg(up=('r', lambda s: (s > 0).sum()), down=('r', lambda s: (s < 0).sum()),
                                 zt=('r', lambda s: (s >= 0.098).sum()), amt=('amount', 'sum')).reset_index()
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

FIN_COLS = ['roe', 'grossprofit_margin', 'netprofit_margin', 'dt_netprofit_yoy', 'debt_to_assets']
CAND = {
    'PB': ['pb'], 'PE': ['pe_ttm'],
    'ROE': ['roe'], '毛利率': ['grossprofit_margin'], '净利率': ['netprofit_margin'],
    '净利增速': ['dt_netprofit_yoy'], '资产负债率(低)': ['debt_to_assets'],
    '质量合成(ROE+毛利+净利)': ['roe', 'grossprofit_margin', 'netprofit_margin'],
    '价值+质量': ['pb', 'roe', 'netprofit_margin'],
    '低量能': ['turn_proxy'], '量稳': ['volstab'], '中反转': ['ret20'], '低振幅': ['amp20'],
    '价值+低量能(跨族)': ['pb', 'turn_proxy'],
}
NEG = {'pb', 'pe_ttm', 'debt_to_assets', 'turn_proxy', 'volstab', 'ret20', 'amp20'}   # 越小越好

def zscore_series(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

def build_snapshot(d):
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][
        ['ts_code', 'fwd20', 'pb', 'pe_ttm', 'turn_proxy', 'volstab', 'ret20', 'amp20']].copy()
    # 合并该日之前（含当日）最新一期财务
    dd = pd.Timestamp(d)
    f = fin[fin['ann_date'] <= dd].groupby('ts_code').tail(1)[['ts_code'] + FIN_COLS]
    snap = snap.merge(f, on='ts_code', how='left')
    return snap

snaps = {d: build_snapshot(d) for d in rebal}
print('快照已建（含财务对齐）')

def run(facs):
    rows = []
    for d in rebal:
        snap = snaps[d][['ts_code', 'fwd20'] + facs].dropna()
        if len(snap) < 150: continue
        z = pd.Series(0.0, index=snap.index)
        for f in facs:
            x = -snap[f] if f in NEG else snap[f]
            z = z + zscore_series(x)
        z = z / len(facs)
        pick = snap.loc[z.nlargest(TOPN).index]
        rows.append(dict(date=d, env=env_map.get(d), net=float(pick['fwd20'].mean() - COST),
                         w=pick.loc[pick['fwd20'] > 0, 'fwd20'], l=-pick.loc[pick['fwd20'] <= 0, 'fwd20']))
    return pd.DataFrame(rows)

def report(df, label, gate=True, year=None):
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
    return dict(n=len(sub), wr=wr, payoff=po, er=100 * sub['net'].mean(), cum=100 * (nav[-1] - 1), dd=dd)

print('\n=== 20 日窗口（长线口径，含环境闸门、成本后）===')
print('%-26s %-6s %5s %7s %7s %9s %9s %8s' % ('因子/组合', '年份', '期数', '胜率%', '盈亏比', 'E(R)净%', '段累计%', '回撤%'))
rows2026 = []
for name, facs in CAND.items():
    df = run(facs)
    for y in (2025, 2026):
        r = report(df, name, year=y)
        if r:
            print('%-26s %-6d %5d %7.1f %7.2f %9.2f %9.1f %8.1f' % (name, y, r['n'], r['wr'], r['payoff'], r['er'], r['cum'], r['dd']))
            if y == 2026: rows2026.append((name, r))
print('\n=== 2026 段排序（20 日窗口，按 E(R) 净）===')
for name, r in sorted(rows2026, key=lambda x: -x[1]['er']):
    print('  %-26s E(R)净 %+6.2f%%  盈亏比 %.2f  胜率 %.1f%%  累计 %+6.1f%%  回撤 %.1f%%' % (
        name, r['er'], r['payoff'], r['wr'], r['cum'], r['dd']))
