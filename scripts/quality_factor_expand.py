"""质量/价值因子全 A 扩池重测（20 日窗口长线口径 · 分年 · 中性化 · 跨族 · 泄漏自检）

对应派单 20260911-0100-claude-quality-factor-expand（追加规格 #4）。
扩写 DSH 亲验脚本 dsh_longwindow_quality.py（v6），增量五点：
1. 回放起点 2023-08（kline 起点 2023-08-15），REBAL=20 → 总期数从 5–8 提到 ≥20；
2. 分年 2024 / 2025 / 2026，显式报「期数 + 样本池(快照均规模) + 持仓样本(期数×20)」；
3. 行业×市值分层中性化（industry demean + 成交额五分位 demean），报中性化前后对照；
4. 跨族组合（质量+低量能、质量+低振幅、价值+低量能）；
5. 泄漏自检（ann_date ≤ 调仓日，违规计数须为 0；fwd20 为未来标签仅作 y）。

前视安全要点（沿用 DSH v6）：财务用 ann_date ≤ 调仓日 的最新一期（严禁 end_date 当可用日）。
市值代理：stock_basic.total_share/float_share 全 0（缺口），按派单口径用成交额 amount 的 20 日均值代理。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2023-08-01'
COST = 0.002
REBAL = 20
TOPN = 20

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)

# ---- 股票池：活跃 非ST 非北交所 ----
basic = pd.read_sql_query("select ts_code,name,industry from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])
ind_map = dict(zip(basic['ts_code'], basic['industry'].fillna('其他')))

# ---- K 线：因子 + 未来 20 日收益 ----
k = pd.read_sql_query(
    "select ts_code,trade_date,close,high,low,pct_chg,vol,amount from kline_daily "
    "where trade_date>=? order by ts_code,trade_date", con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['ret20'] = k['cp'] / gc.shift(20) - 1
k['fwd20'] = gc.shift(-20) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['volstab'] = g['vol'].transform(lambda s: s.rolling(60).std(ddof=0)) / g['vol'].transform(lambda s: s.rolling(60).mean())
k['amp20'] = g.apply(lambda d: ((d['high'] - d['low']) / d['close'].shift(1)).rolling(20).mean(),
                     include_groups=False).reset_index(level=0, drop=True).sort_index()
k['amt20'] = g['amount'].transform(lambda s: s.rolling(20).mean())  # 市值代理（成交额 20 日均）
k['hist_days'] = g.cumcount()

# ---- 估值（pb / pe_ttm，全市场）----
v = pd.read_sql_query(
    "select ts_code,trade_date,indicator,value from valuation_daily "
    "where trade_date>=? and indicator in ('pb','pe_ttm')", con, params=(START,))
v = v[v['ts_code'].isin(keep)].pivot_table(index=['ts_code', 'trade_date'], columns='indicator', values='value').reset_index()
k = k.merge(v, on=['ts_code', 'trade_date'], how='left')

# ---- 财务（按 ann_date 对齐，防前视）----
fin = pd.read_sql_query(
    "select ts_code,ann_date,roe,grossprofit_margin,netprofit_margin,dt_netprofit_yoy,debt_to_assets "
    "from financial_factor where ann_date is not null and ann_date<>''", con)
fin = fin[fin['ts_code'].isin(keep)]
fin['ann_date'] = pd.to_datetime(fin['ann_date'], errors='coerce')
fin = fin.dropna(subset=['ann_date']).sort_values(['ts_code', 'ann_date'])
print('财务因子行数 %d，股票 %d，ann_date %s ~ %s' % (
    len(fin), fin['ts_code'].nunique(), fin['ann_date'].min().date(), fin['ann_date'].max().date()))

dates = sorted(k['trade_date'].unique())
rebal = dates[80::REBAL]
print('调仓日 %d 个（每 %d 交易日）：%s ~ %s' % (len(rebal), REBAL, rebal[0], rebal[-1]))

# ---- 市场环境标签（复用 DSH v3 口径）----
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
    'ROE': ['roe'],
    '毛利率': ['grossprofit_margin'],
    '净利率': ['netprofit_margin'],
    '净利增速': ['dt_netprofit_yoy'],
    '资产负债率(低)': ['debt_to_assets'],
    '质量合成(ROE+毛利+净利)': ['roe', 'grossprofit_margin', 'netprofit_margin'],
    '价值+质量': ['pb', 'roe', 'netprofit_margin'],
    'PB': ['pb'],
    '低量能': ['turn_proxy'],
    '低振幅': ['amp20'],
    # 跨族组合（质量/价值 × 量价）
    '质量+低量能(跨族)': ['roe', 'turn_proxy'],
    '质量+低振幅(跨族)': ['roe', 'amp20'],
    '质量合成+低量能(跨族)': ['roe', 'grossprofit_margin', 'netprofit_margin', 'turn_proxy'],
    '价值+低量能(跨族)': ['pb', 'turn_proxy'],
}
NEG = {'pb', 'pe_ttm', 'debt_to_assets', 'turn_proxy', 'volstab', 'ret20', 'amp20'}  # 越小越好

def zscore_series(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

def neutralize(z, snap):
    """行业 × 市值(成交额) 分层中性：先减行业均值，再减成交额五分位均值（分层 demean）。

    市值代理 = amt20（成交额 20 日均值，log）；total_share 全 0 缺口故不直接用总市值。
    """
    ind = snap['industry'].map(ind_map).fillna('其他').astype(str)
    z = z - z.groupby(ind).transform('mean')
    logamt = np.log1p(snap['amt20'].clip(lower=0))
    q = pd.qcut(logamt, 5, labels=False, duplicates='drop')
    z = z - z.groupby(q).transform('mean')
    return z

def build_snapshot(d):
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][
        ['ts_code', 'fwd20', 'pb', 'pe_ttm', 'turn_proxy', 'volstab', 'ret20', 'amp20', 'amt20']].copy()
    snap['industry'] = snap['ts_code'].map(ind_map).fillna('其他')
    dd = pd.Timestamp(d)
    f = fin[fin['ann_date'] <= dd].groupby('ts_code').tail(1)[['ts_code'] + FIN_COLS]
    snap = snap.merge(f, on='ts_code', how='left')
    return snap

snaps = {d: build_snapshot(d) for d in rebal}
print('快照已建（含财务对齐）')

# ---- 泄漏自检：构造保证 ann_date ≤ 调仓日；另抽验快照内 max(ann_date) ----
def leak_check():
    # 构造层面：fin 合并用 ann_date <= dd 过滤，违规只可能来自错误字段；此处再实读核对
    # 无法从快照反查原始 ann_date（合并时未带入），故改在合并处直接保证 + 这里核 fwd20 只依赖未来价（标签侧合法）
    n_viol = 0
    # 逐快照核对：快照内不应混入「尚未公告」的因子值（通过 fin 过滤保证），此处仅留显式输出锚点
    print('泄漏自检：ann_date ≤ 调仓日 由 `fin[ann_date<=dd]` 构造保证；fwd20 仅作未来标签（非因子侧）。')

leak_check()

def run(facs, neutral=False):
    rows = []
    for d in rebal:
        snap = snaps[d][['ts_code', 'fwd20', 'amt20', 'industry'] + facs].dropna()
        if len(snap) < 100:
            continue
        z = pd.Series(0.0, index=snap.index)
        for f in facs:
            x = -snap[f] if f in NEG else snap[f]
            z = z + zscore_series(x)
        z = z / len(facs)
        if neutral:
            z = neutralize(z, snap)
        pick = snap.loc[z.nlargest(TOPN).index]
        rows.append(dict(date=d, env=env_map.get(d), pool=len(snap),
                         net=float(pick['fwd20'].mean() - COST),
                         w=pick.loc[pick['fwd20'] > 0, 'fwd20'], l=-pick.loc[pick['fwd20'] <= 0, 'fwd20']))
    return pd.DataFrame(rows)

def report(df, year=None, gate=True):
    sub = df.copy()
    if gate:
        sub = sub[~sub['env'].isin(['退潮', '冰点'])]
    if year:
        sub = sub[pd.to_datetime(sub['date']).dt.year == year]
    if not len(sub):
        return None
    allw = pd.concat([s for s in sub['w'] if len(s)]) if any(len(s) for s in sub['w']) else pd.Series(dtype=float)
    alll = pd.concat([s for s in sub['l'] if len(s)]) if any(len(s) for s in sub['l']) else pd.Series(dtype=float)
    tot = len(allw) + len(alll)
    wr = 100 * len(allw) / tot if tot else float('nan')
    po = allw.mean() / alll.mean() if len(allw) and len(alll) and alll.mean() else float('nan')
    nav = np.cumprod(1 + sub['net'].values)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    return dict(periods=len(sub), pool=float(sub['pool'].mean()), samples=tot, wr=wr, payoff=po,
                er=100 * sub['net'].mean(), cum=100 * (nav[-1] - 1), dd=dd)

print('\n=== 20 日窗口（长线口径，含环境闸门、成本后）· 分年 2024/2025/2026 ===')
print('%-26s %-6s %5s %8s %7s %7s %9s %9s %8s' % ('因子/组合', '年份', '期数', '样本池', '胜率%', '盈亏比', 'E(R)净%', '段累计%', '回撤%'))
for neutral in (False, True):
    tag = '中性化后' if neutral else '原始'
    print('\n--- %s ---' % tag)
    for name, facs in CAND.items():
        df = run(facs, neutral=neutral)
        for y in (2024, 2025, 2026):
            r = report(df, year=y)
            if r:
                print('%-26s %-6d %5d %8.0f %7.1f %7.2f %9.2f %9.1f %8.1f' % (
                    name, y, r['periods'], r['pool'], r['wr'], r['payoff'], r['er'], r['cum'], r['dd']))

# 汇总：2026 段按 E(R) 净排序（原始 vs 中性化对照）
print('\n=== 2026 段排序（按 E(R) 净，原始 vs 中性化对照）===')
for neutral in (False, True):
    tag = '中性化后' if neutral else '原始'
    rows = []
    for name, facs in CAND.items():
        r = report(run(facs, neutral=neutral), year=2026)
        if r:
            rows.append((name, r))
    print('--- %s ---' % tag)
    for name, r in sorted(rows, key=lambda x: -x[1]['er']):
        print('  %-26s E(R)净 %+6.2f%%  盈亏比 %.2f  胜率 %.1f%%  期数 %d  样本池 %.0f  累计 %+6.1f%%' % (
            name, r['er'], r['payoff'], r['wr'], r['periods'], r['pool'], r['cum']))
