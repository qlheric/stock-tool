"""Claude 复现：跨族组合 PT / PTS 2026 段（口径锁定 = scripts/dsh_multifactor_2026.py，只读不可改）

复现对象（DSH 派单 20260911-2010 第 3 项，裁定 F-1）：
  PT  = pb × turn_proxy            （价值族 × 量价族）
  PTS = pb × turn_proxy × volstab  （价值族 × 量价族）
目标（2026 段）：
  PT  E(R)净 +0.60% / 17 期 / 盈亏比 1.42 / 胜率 48.2%
  PTS E(R)净 +0.76% / 17 期 / 盈亏比 1.21 / 胜率 56.5%

基线口径逐条对应（scripts/dsh_multifactor_2026.py 行号）：
  L21 DB 只读 mode=ro；L22 START=2024-06-01；L23 COST=0.002；L24 REBAL=5；L25 TOPN=20
  L28-31 池子：stock_basic is_active=1 且 非ST 且 非.BJ
  L33-49 因子：turn_proxy=vol/MA60(vol)、volstab=std60(ddof=0)/mean60、fwd5=cp.shift(-5)/cp-1
  L51-53 pb 来自 valuation_daily(indicator='pb')，left merge
  L55-69 环境标签 冰点/高潮/退潮/复苏（全市场按日）；闸门 = 剔除 退潮/冰点（L116）
  L71-72 rebal = dates[60::5]（START 起第 60 个交易日开始，每 5 日）
  L93-99 score_of：先取 -x，再 ddof=0 标准化，多因子等权平均（负向因子=越小越好）
  L105-110 快照：hist_days>=120、fwd5+因子 dropna、样本数<200 跳过；取 score top20；net=mean(fwd5)-COST
  L120-124 胜率/盈亏比 = 跨"个股-期"池化（非按期的平均胜率），w: fwd5>0，l: fwd5<=0

本脚本额外输出（归因用）：
  - 未加闸门期数、成本前 E(R)、成本扣减量、Top20 vs Bottom20 对照（证明这不是多空 spread）
  - 目标 vs 实测 逐项差值表

运行：G:\\workagent1\\stock-tool\\backend\\.venv\\Scripts\\python.exe scripts\\claude_crossfamily_repro_20260912.py
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
COST = 0.002
REBAL = 5
TOPN = 20

# 派单给出的目标值（2026 段）
TARGET = {
    'PT':  dict(periods=17, er=0.60, payoff=1.42, wr=48.2),
    'PTS': dict(periods=17, er=0.76, payoff=1.21, wr=56.5),
}
COMBOS = {
    'PT':  ['pb', 'turn_proxy'],
    'PTS': ['pb', 'turn_proxy', 'volstab'],
}

# ---------------- 数据（严格照基线 L27-L53） ----------------
con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query(
    "select ts_code,trade_date,close,high,low,pct_chg,vol,amount from kline_daily where trade_date>=? order by ts_code,trade_date",
    con, params=(START,))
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
k['hist_days'] = g.cumcount()

v = pd.read_sql_query(
    "select ts_code,trade_date,value from valuation_daily where trade_date>=? and indicator='pb'",
    con, params=(START,))
v = v[v['ts_code'].isin(keep)].rename(columns={'value': 'pb'})
k = k.merge(v, on=['ts_code', 'trade_date'], how='left')

# ---------------- 环境闸门（严格照基线 L55-L69） ----------------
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


def score_of(snap, facs):
    """负向因子 → 取 -x，ddof=0 标准化，等权平均（基线 L93-L99）"""
    z = pd.Series(0.0, index=snap.index)
    for f in facs:
        s = -snap[f]
        sd = s.std(ddof=0)
        z = z + ((s - s.mean()) / sd if sd else s * 0)
    return z / len(facs)


# ---------------- 跑组合（基线 L101-L111 + 额外口径探针） ----------------
probes = {}
for name, facs in COMBOS.items():
    rows = []
    for d in rebal:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'fwd5'] + facs].dropna()
        if len(snap) < 200: continue
        sc = score_of(snap, facs)
        pick = snap.loc[sc.nlargest(TOPN).index]
        bottom = snap.loc[sc.nsmallest(TOPN).index]          # 归因用：Bottom20（证明非 spread）
        rows.append(dict(date=d, env=env_map.get(d),
                         gross=pick['fwd5'].mean(),              # 成本前
                         net=pick['fwd5'].mean() - COST,         # 基线口径：多头绝对收益 - 0.2%
                         spread=pick['fwd5'].mean() - bottom['fwd5'].mean(),
                         bot=bottom['fwd5'].mean(),
                         n=len(snap),
                         w=pick.loc[pick['fwd5'] > 0, 'fwd5'],
                         l=-pick.loc[pick['fwd5'] <= 0, 'fwd5']))
    probes[name] = pd.DataFrame(rows)


def summarize(df, gate=True, year=None):
    """基线 L113-L128。胜率/盈亏比为跨个股-期池化。"""
    sub = df.copy()
    if gate:
        sub = sub[~sub['env'].isin(['退潮', '冰点'])]
    if year:
        sub = sub[pd.to_datetime(sub['date']).dt.year == year]
    if not len(sub): return None
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    tot = len(allw) + len(alll)
    return dict(periods=len(sub),
                wr=100 * len(allw) / tot if tot else float('nan'),
                payoff=allw.mean() / alll.mean() if len(allw) and len(alll) and alll.mean() else float('nan'),
                er=100 * sub['net'].mean(),
                gross=100 * sub['gross'].mean(),
                spread=100 * sub['spread'].mean(),
                bot=100 * sub['bot'].mean(),
                n_per=sub['n'].mean(),
                cum=100 * (np.cumprod(1 + sub['net'].values)[-1] - 1))


print('=== 复现口径锁定：PT = pb×turn_proxy ； PTS = pb×turn_proxy×volstab（2026 段，含退潮/冰点空仓闸门，成本后）===')
print('%-6s %-6s %5s %8s %8s %8s %7s %9s %10s %9s' % (
    '组合', '年份', '期数', 'E(R)净%', 'E(R)毛%', '成本%', '胜率%', '盈亏比', 'Top-Bot%', '样本/期'))

results = {}
for name in COMBOS:
    for y in (2025, 2026):
        r = summarize(probes[name], gate=True, year=y)
        if r is None: continue
        print('%-6s %-6d %5d %8.2f %8.2f %8.2f %7.1f %9.2f %10.2f %9.0f' % (
            name, y, r['periods'], r['er'], r['gross'], r['gross'] - r['er'],
            r['wr'], r['payoff'], r['spread'], r['n_per']))
        if y == 2026:
            results[name] = r

# 归因探针：闸门 / 年份 的边界
print('\n=== 归因探针（2026，PT）===')
for gate in (True, False):
    r = summarize(probes['PT'], gate=gate, year=2026)
    print('  闸门=%s → 期数 %d   E(R)净 %+.2f%%   胜率 %.1f%%   盈亏比 %.2f' % (
        '开' if gate else '关', r['periods'], r['er'], r['wr'], r['payoff']))
ungated = probes['PT'][~probes['PT']['env'].isin(['退潮', '冰点'])]
print('  2026 全期数(未按年筛): %d ；2026 内有闸门期数: %d ；被闸门剔除的 2026 期数: %d' % (
    len(probes['PT'][pd.to_datetime(probes['PT']['date']).dt.year == 2026]),
    len(ungated[pd.to_datetime(ungated['date']).dt.year == 2026]),
    len(probes['PT'][pd.to_datetime(probes['PT']['date']).dt.year == 2026]) -
    len(ungated[pd.to_datetime(ungated['date']).dt.year == 2026])))
print('  2026 各期环境分布: %s' % dict(probes['PT'][pd.to_datetime(probes['PT']['date']).dt.year == 2026]['env'].value_counts()))

# ---------------- 数据可得性归因：2026 各调仓日快照样本数 ----------------
print('\n=== 数据可得性归因（2026 各调仓日，含 pb 组合 vs 无 pb 对照）===')
print('%-12s %8s %8s %6s %6s' % ('调仓日', 'PT(含pb)', 'T(无pb)', '环境', '闸门'))
for d in [x for x in rebal if x >= '2026-01-01']:
    ns = {}
    for nm, facs in (('pt', COMBOS['PT']), ('ctl', ['turn_proxy'])):
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'fwd5'] + facs].dropna()
        ns[nm] = len(snap)
    e = env_map.get(d)
    print('%-12s %8d %8d %6s %6s' % (
        d, ns['pt'], ns['ctl'], e, '空仓' if e in ('退潮', '冰点') else '持仓'))

# ---------------- 逐项对照表 ----------------
print('\n=== 目标 vs 实测 逐项对照（2026 段）===')
TOL = {'periods': 0, 'er': 0.05, 'payoff': 0.05, 'wr': 0.5}
print('%-6s %-10s %10s %10s %10s %6s' % ('组合', '指标', '目标值', '实测值', '差值', '命中'))
allhit = True
for name, tgt in TARGET.items():
    r = results.get(name)
    if r is None:
        print('%-6s 组合无结果' % name); allhit = False; continue
    for key, label_cn in (('periods', '期数'), ('er', 'E(R)净%'), ('payoff', '盈亏比'), ('wr', '胜率%')):
        tv, mv = tgt[key], r[key]
        dv = mv - tv
        hit = abs(dv) <= TOL[key]
        allhit &= hit
        print('%-6s %-10s %10.2f %10.2f %10.2f %6s' % (name, label_cn, tv, mv, dv, '命中' if hit else '未中'))

print('\n复现结论：%s' % ('复现成功（四项全部命中）' if allhit else '复现失败（存在未命中项，见上表差值）'))

# 自检（ponytail：最小可运行断言，逻辑破坏即失败）
assert len(results) == 2, '两个组合都必须有 2026 结果'
assert results['PT']['periods'] > 0, '期数必须为正'
assert results['PT']['gross'] > results['PT']['er'], '成本必须扣减'
assert TARGET['PT']['er'] == 0.60, '目标口径被误改'
print('自检通过：2 组合有结果 / 期数>0 / 成本已扣 / 目标常量未改')
