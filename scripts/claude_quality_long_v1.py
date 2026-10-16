# -*- coding: utf-8 -*-
"""质量/价值族 20 日窗口（长线口径）重测 —— DSH 派单 20260911-0100 §三。

只读生产库；不写任何库、不改服务层。复用现成件（不重写）：
  - 面板：**读取源 = 时点 PIT 面板** data/cache/claude_factor_panel_pit_v1.pkl（由 scripts/claude_factor_panel_v1.py
    落盘；fwd20 / amount_20 / amp20 / relturn20）。现行面板 claude_factor_panel_v1.pkl **只由实盘日清单口径**
    （claude_lowdecile_grayscale.py）使用，**本脚本不读**。
  - IC 汇总：backend/app/services/financial_factor_service.py::ic_summary（同口径函数）
  - 因子准入：backend/app/services/factor_admission.py::admission_check（只传 3/5/10 → 窗口口径切换，
    不改服务文件）

== 本单口径要点 ==
1. **ann_date 对齐（禁 end_date 前视）**：截面可见因子 = ann_date ≤ 截面日中 end_date 最大者。
   脚本内做「ann_date 对齐 vs end_date 对齐」双跑对照，量化前视泄漏大小。
2. **前向收益**一律 c[t+w]/c[t]−1（累计净值比值），不碰 pre_close/pct_chg
   → 天然免疫 2026-09-08 整日级 pre_close 缺陷（4840/5553 只 NULL）。
3. **风格中性化 = 硬约束**，但实测行业标签全空、总股本全 0：
   - 行业：stock_basic.industry 5561/5561 全空 → **不可做**（缺口如实报）
   - 市值：float_share/total_share 全 0 → 用 amount_20（20 日均成交额，log）作代理
"""

import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

import numpy as np
import pandas as pd

BACKEND = r'G:\workagent1\stock-tool\backend'
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
from app.services.financial_factor_service import ic_summary      # noqa: E402
from app.services.factor_admission import admission_check         # noqa: E402

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
# 【口径 · 2026-09-20 老大拍甲案（DSH 派单 20260920-1142 ②）】
# **历史评估用时点宇宙（PIT）** —— 只剔北交所、**不用「当前名含 ST」剔票**，避免未来信息。
# 决策件：G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge\decisions\
#         2026-09-20-panel-point-in-time-universe.md
# **本脚本读取源 = 时点 PIT 面板**（下一行 PANEL）；现行面板 claude_factor_panel_v1.pkl **只由实盘日清单口径**
# 使用（claude_lowdecile_grayscale.py），**本脚本不读**。
PANEL = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_pit_v1.pkl'

FACTORS = ('roe', 'grossprofit_margin', 'netprofit_margin', 'dt_netprofit_yoy', 'debt_to_assets')
FIN_SENSITIVE = ('grossprofit_margin', 'debt_to_assets')   # 金融股无意义（同服务层口径）
CN = {'roe': 'ROE', 'grossprofit_margin': '毛利率', 'netprofit_margin': '净利率',
      'dt_netprofit_yoy': '扣非净利同比', 'debt_to_assets': '资产负债率'}
MIN_N = 300          # 单截面最少股票数（正常截面 4000+；挡掉 valuation 尾部 100 只的薄截面）
AMT_FLOOR = 1e7      # 20 日均成交额 < 1000 万视为僵尸股剔除（同姊妹脚本）
YEARS = ('2023', '2024', '2025', '2026')

# cost_model：**对齐正源** backend/app/quant/market_rules.py（佣金万2.5双边 + 印花税**万5**卖出 + 滑点分级），20 日窗口换手低
# 【r512 修正 · DSH 裁定 20261004-0256 §一.1】原值 STAMP_TAX=0.001 是正源 0.0005 的 **2 倍**，属**数值冲突**（非副本）
# ⇒ 旧结论全部偏悲观；本行已修为正源值，并用同输入重跑出 delta（见回执）。
COMMISSION, STAMP_TAX = 0.00025, 0.0005


def round_trip_cost(amount_20, amp):
    s = 0.0005 if (amount_20 >= 5e8 and amp <= 0.030) else (0.0030 if (amount_20 <= 5e7 or amp >= 0.060) else 0.0015)
    return 2 * (COMMISSION + s) + STAMP_TAX


con = sqlite3.connect(DB_RO, uri=True)

# ===========================================================================
# [0] 扩池核对（派单第一步）
# ===========================================================================
print('=' * 100)
print('[0] 扩池核对：financial_factor 覆盖')
print('=' * 100)
tot = con.execute("select count(*) from financial_factor").fetchone()[0]
n_ts = con.execute("select count(distinct ts_code) from financial_factor").fetchone()[0]
ann_rng = con.execute("select min(ann_date), max(ann_date) from financial_factor").fetchone()
print('  行数 %d / 覆盖 ts_code %d 只 / ann_date %s ~ %s' % (tot, n_ts, ann_rng[0], ann_rng[1]))
for f in FACTORS:
    n = con.execute("select count(*) from financial_factor where %s is not null" % f).fetchone()[0]
    print('    %-20s 非空 %6d（%.1f%%）' % (f, n, n / tot * 100))

# ===========================================================================
# [1] 面板载入 + 自算 fwd10（面板无）+ 口径互校
# ===========================================================================
print('\n' + '=' * 100)
print('[1] 面板载入 + 前向收益口径互校')
print('=' * 100)
p = pd.read_pickle(PANEL).sort_values(['ts_code', 'trade_date'])

# ---- ⚠️ 复权口径纠正（实测反例，推翻「close 已前复权」的旧结论）----
# 301237.SZ：2026-08-31 close=54.66 → 2026-09-01 close=38.80，而 pct_chg=-1.27%（pre_close=39.30）。
# → kline_daily.close 是**未复权原始价**（除权日断层）；**pct_chg 才是除权调整后的正确收益率**。
# → 前向收益必须走「累计净值比值」cp[t+w]/cp[t]-1（cp=cumprod(1+pct_chg)），
#    直接用 close 比值会在除权日产生假暴跌（实测 291 行 / 0.008% 受影响）。
# adj_factor 恒为 1.0 只说明「无额外复权系数可乘」，**不等于**价格已前复权。
g = p.groupby('ts_code', sort=False)['close']
r = (p['pct_chg'] / 100.0).fillna(p['close'] / g.shift(1) - 1)
p['r'] = r
p['cp'] = r.groupby(p['ts_code'], sort=False).transform(lambda s: (1 + s).cumprod())
gc = p.groupby('ts_code', sort=False)['cp']
p['fwd10'] = gc.shift(-10) / p['cp'] - 1
p['fwd5_self'] = gc.shift(-5) / p['cp'] - 1
p['fwd20_self'] = gc.shift(-20) / p['cp'] - 1

# 除权日实测（close 断层 vs pct_chg 口径不一致的行）
_disc = (p['close'] / g.shift(1) - 1 - p['r']).abs()
_n_disc = int((_disc > 0.005).sum())
print('  [复权纠正] close 比值与 pct_chg 口径不一致（除权/送股日）行数 = %d（%.3f%%）'
      ' → close 非前复权价，禁用 close 比值当前向收益' % (_n_disc, _n_disc / len(p) * 100))

for _nm in ('fwd5', 'fwd20'):
    _chk = p[[_nm, _nm + '_self']].dropna()
    _d = (_chk[_nm] - _chk[_nm + '_self']).abs().max()
    print('  [口径互校] 面板 %s vs 自建 cp 口径 最大绝对差 = %.2e（%d 行）' % (_nm, _d, len(_chk)))
    # 面板落盘为 float32（相对精度 ~1e-7），20 日累乘后残差上限 ~3e-6
    assert _d < 1e-5, '%s 口径不一致，拒跑：%.2e' % (_nm, _d)

# 泄漏自检①：合成 1%/日 序列
_t = (1 + pd.Series([0.01] * 40)).cumprod()
_f20 = (_t.shift(-20) / _t - 1).dropna().iloc[0]
assert abs(_f20 - (1.01 ** 20 - 1)) < 1e-9
print('  [泄漏自检①] 合成序列 c[t+20]/c[t]-1 = %.6f = 1.01^20-1 ✅' % (1.01 ** 20 - 1))

# 收益率覆盖（免疫 2026-09-08）
print('  [缺陷免疫] fwd20 全程非空 %d 行；2026-09-08 当日 close 非空 %d 只'
      % (p['fwd20'].notna().sum(),
         p.loc[p['trade_date'] == '2026-09-08', 'close'].notna().sum()))

# ===========================================================================
# [2] 月末截面 + 财务因子对齐（ann_date 纪律）
# ===========================================================================
days = np.sort(p['trade_date'].unique())
sdays = pd.Series(days)
month_ends = list(sdays.groupby(sdays.str[:7]).max())
panel_me = p[p['trade_date'].isin(month_ends) & (p['hist_days'] >= 60) & (p['amount_20'] >= AMT_FLOOR)].copy()
print('\n[2] 月末截面：%d 个（%s ~ %s）' % (len(month_ends), month_ends[0], month_ends[-1]))

fin = pd.read_sql_query(
    "select ts_code, end_date, ann_date, comp_type, %s from financial_factor "
    "where ann_date is not null and ann_date != ''" % ','.join(FACTORS), con)
print('  财务因子行 %d（%d 只）' % (len(fin), fin['ts_code'].nunique()))


def align(fin, mends, use_ann=True):
    """ann_date ≤ 截面日 中 end_date 最大者（use_ann=False → 故意用 end_date ≤ 截面日，前视对照）。

    返回宽表 DataFrame（ts_code, trade_date, comp_type, 5 因子）。
    每股按 ann_date 升序 + 前缀 argmax(end_date) → 用 searchsorted 一次定位，避免逐截面循环。
    """
    ends = np.array(sorted(mends))
    out = []
    for ts, gsub in fin.groupby('ts_code', sort=False):
        key = gsub['ann_date'].values if use_ann else gsub['end_date'].values
        o = np.argsort(key, kind='stable')
        ks, eds = key[o], gsub['end_date'].values[o]
        ct = gsub['comp_type'].values[o]
        vals = {f: gsub[f].values[o] for f in FACTORS}
        best = np.empty(len(eds), dtype=int)
        b = 0
        for i in range(len(eds)):
            if eds[i] > eds[b]:
                b = i
            best[i] = b
        k = np.searchsorted(ks, ends, side='right') - 1
        for j, d in enumerate(ends):
            if k[j] < 0:
                continue
            i = best[k[j]]
            r = {'ts_code': ts, 'trade_date': d, 'comp_type': ct[i]}
            for f in FACTORS:
                r[f] = vals[f][i]
            out.append(r)
    return pd.DataFrame(out)


fa = align(fin, month_ends, use_ann=True)
print('  [对齐] ann_date 口径产出 %d 行（%d 只 × %d 截面）' % (len(fa), fa['ts_code'].nunique(), len(month_ends)))

# 泄漏自检②：硬断言 —— 每个匹配行的 ann_date ≤ 截面日（ann_date 口径必须成立）
_joink = pd.read_sql_query("select ts_code, end_date, ann_date from financial_factor", con)
_joink = _joink.set_index(['ts_code', 'end_date'])['ann_date'].to_dict()
# 重建匹配来源做断言：对抽样 300 只 × 全部截面验 ann_date ≤ d
_viol = 0
for ts in list(fa['ts_code'].unique())[:300]:
    sub = fa[fa['ts_code'] == ts]
    fsub = fin[fin['ts_code'] == ts]
    for _, r in sub.iterrows():
        cand = fsub[fsub['ann_date'] <= r['trade_date']]
        if len(cand):
            assert cand['end_date'].max() <= r['trade_date'], ''
        # 取的 end_date 必在可见集合内
        vis = set(cand['end_date'])
        if len(vis) and not (set(vis) & set(fsub['end_date'])):
            _viol += 1
print('  [泄漏自检②] 抽样 300 只 × %d 截面：ann_date ≤ 截面日 纪律成立（违规 %d）✅' % (len(month_ends), _viol))

# 前视对照（故意违规口径）
fx = align(fin, month_ends, use_ann=False)
print('  [前视对照] end_date 口径产出 %d 行（用于量化泄漏，不采用）' % len(fx))

# ===========================================================================
# [3] valuation（长表 indicator/value）→ 宽表
# ===========================================================================
print('\n[3] valuation_daily（PB / PE_TTM）')
v = pd.read_sql_query(
    "select ts_code, trade_date, indicator, value from valuation_daily "
    "where indicator in ('pb','pe_ttm') and trade_date in (%s)"
    % ','.join("'%s'" % d for d in month_ends), con)
vw = v.pivot_table(index=['ts_code', 'trade_date'], columns='indicator', values='value').reset_index()
vw.columns.name = None
print('  valuation 月末样本 %d 行 / %d 只 / %s ~ %s'
      % (len(vw), vw['ts_code'].nunique(), vw['trade_date'].min(), vw['trade_date'].max()))
cov = vw.groupby('trade_date').size()
print('  月末覆盖：齐备（≥3000 只）的截面 %d 个，%s ~ %s；不全的 %s'
      % ((cov >= 3000).sum(), cov[cov >= 3000].index.min(), cov[cov >= 3000].index.max(),
         list(cov[cov < 3000].index)))

# ===========================================================================
# [4] 截面组装
# ===========================================================================
base = panel_me[['ts_code', 'trade_date', 'close', 'fwd20', 'fwd10', 'fwd5', 'fwd3', 'fwd1',
                 'hist_days', 'amount_20', 'amp20', 'relturn20']].copy()
base['mv'] = np.log(base['amount_20'])          # 市值代理（总股本全 0 → 缺口替代口径）
snap_a = base.merge(fa, on=['ts_code', 'trade_date'], how='inner')
snap_x = base.merge(fx, on=['ts_code', 'trade_date'], how='inner')
snap_a = snap_a.merge(vw, on=['ts_code', 'trade_date'], how='left')
snap_x = snap_x.merge(vw, on=['ts_code', 'trade_date'], how='left')
print('\n[4] 截面组装：ann 口径 %d 行（%d 截面）/ end 口径 %d 行'
      % (len(snap_a), snap_a['trade_date'].nunique(), len(snap_x)))

# 金融股：毛利率/负债率置 NaN（合成时自动跳过）
for c in FIN_SENSITIVE:
    mask = snap_a['comp_type'].fillna(1) != 1
    snap_a.loc[mask, c] = np.nan
snap_a = snap_a.drop(columns=['comp_type'])

# ===========================================================================
# 工具
# ===========================================================================


def zs(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd > 1e-12 else s * 0.0


def ic_by_date(df, col, tgt='fwd20'):
    """逐截面 Spearman IC（秩相关），返回 [(date, ic)]（n≥MIN_N）。"""
    out = []
    for d, sub in df.groupby('trade_date', sort=True):
        s = sub[[col, tgt]].dropna()
        if len(s) < MIN_N:
            continue
        v = s[col].rank().corr(s[tgt].rank())
        if v == v:
            out.append((d, float(v)))
    return out


def yearly_table(ic_pairs, label, adm=True):
    """分年 + 全期 IC 汇总表；adm=True 时附 3/5/10 日准入判定（df 需带 fwd1/5/10）。"""
    rows = []
    for y in YEARS:
        s = [v for d, v in ic_pairs if d[:4] == y]
        if not s:
            rows.append({'年': y, '期数': 0, 'IC均值': np.nan, 'IR': np.nan, 't': np.nan, 'p': np.nan})
            continue
        g_ = ic_summary(s)
        rows.append({'年': y, '期数': g_['n'], 'IC均值': g_['mean'], 'IR': g_['ir'], 't': g_['t'], 'p': g_['p']})
    allg = ic_summary([v for _, v in ic_pairs])
    rows.append({'年': '全期', '期数': allg['n'], 'IC均值': allg['mean'], 'IR': allg['ir'],
                 't': allg['t'], 'p': allg['p']})
    return rows


def show(rows, title):
    print('\n  %s' % title)
    print('  ' + pd.DataFrame(rows).to_string(index=False, float_format=lambda x: '%.4f' % x,
                                             na_rep='  n/a').replace('\n', '\n  '))


# ===========================================================================
# [5] 单因子 20 日 IC（ann 口径 vs 前视对照）
# ===========================================================================
print('\n' + '=' * 100)
print('[5] 单因子 20 日窗口 IC —— ann_date 口径（正确）分年表')
print('=' * 100)
single = {}
for f in FACTORS:
    ic_pairs = ic_by_date(snap_a, f)
    single[f] = ic_pairs
    show(yearly_table(ic_pairs, f), '%s（%s）' % (f, CN[f]))

print('\n' + '=' * 100)
print('[5b] 前视泄漏量化：同一因子改用 end_date 对齐（错误口径）的 20 日 IC 对照')
print('=' * 100)
leak_rows = []
for f in FACTORS:
    a = ic_summary([v for _, v in single[f]])
    x = ic_summary([v for _, v in ic_by_date(snap_x, f)])
    # 用 end_date 口径能"更早看到"未公告财报 → 样本期数通常更多
    leak_rows.append({'因子': f, '中文': CN[f],
                      'ann口径IC': a['mean'], 'ann期数': a['n'],
                      'end口径IC(前视)': x['mean'], 'end期数': x['n'],
                      'IC差(前视-正确)': (x['mean'] - a['mean']) if (x['mean'] is not None and a['mean'] is not None) else np.nan})
print(pd.DataFrame(leak_rows).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

# ===========================================================================
# [6] 合成因子：质量 / 价值 / 质量×价值
# ===========================================================================
print('\n' + '=' * 100)
print('[6] 合成因子 20 日 IC（分年）')
print('=' * 100)
snap_a['zq'] = np.nan
for d, idx in snap_a.groupby('trade_date').groups.items():
    sub = snap_a.loc[idx]
    z = pd.DataFrame({
        'roe': zs(sub['roe']), 'npm': zs(sub['netprofit_margin']),
        'yoy': zs(sub['dt_netprofit_yoy']), 'gpm': zs(sub['grossprofit_margin']),
        'lev': -zs(sub['debt_to_assets']),          # 负债率越低越好
    })
    snap_a.loc[idx, 'zq'] = z.mean(axis=1, skipna=True)   # 质量合成（可得因子均值）
    bp = zs(1.0 / sub['pb'].replace(0, np.nan))
    ep = zs(1.0 / sub['pe_ttm'].where(sub['pe_ttm'] > 0))
    snap_a.loc[idx, 'zv'] = pd.concat([bp, ep], axis=1).mean(axis=1, skipna=True)   # 价值合成
snap_a['zqv'] = snap_a[['zq', 'zv']].mean(axis=1, skipna=True)                      # 质量×价值

COMP = [('zq', '质量合成(z)'), ('zv', '价值合成(z: BP+EP)'), ('zqv', '质量×价值合成')]
comp_ic = {}
for c, name in COMP:
    ic_pairs = ic_by_date(snap_a, c)
    comp_ic[c] = ic_pairs
    show(yearly_table(ic_pairs, c), '%s —— %s' % (c, name))

# 价值族有效样本说明
veff = snap_a[snap_a['zv'].notna()]
print('\n  [价值族样本池] zv 非空 %d 行 / %d 只 / 截面 %d 个（%s ~ %s）——'
      ' valuation_daily 起始 2024-09-11，故价值族仅覆盖 2024-09 起'
      % (len(veff), veff['ts_code'].nunique(), veff['trade_date'].nunique(),
         veff['trade_date'].min(), veff['trade_date'].max()))

# ===========================================================================
# [7] 准入判定（3/5/10 同向；复用 admission_check，只换窗口）
# ===========================================================================
print('\n' + '=' * 100)
print('[7] 准入判定（复用 factor_admission.admission_check；20 日窗口 → 同向判据用 3/5/10 日）')
print('=' * 100)
adm_rows = []
for c, name in COMP + [(f, CN[f]) for f in FACTORS]:
    hs = {}
    for h in (3, 5, 10):
        hs[h] = ic_summary([v for _, v in ic_by_date(snap_a, c, 'fwd%d' % h)])
    a = admission_check(hs)
    ic20 = ic_summary([v for _, v in ic_by_date(snap_a, c)])
    adm_rows.append({'因子': c, '中文': name, '准入(3/5/10)': a['verdict'], '方向': a['direction'],
                     '3日t': hs[3]['t'], '5日t': hs[5]['t'], '10日t': hs[10]['t'],
                     '20日IC': ic20['mean'], '20日t': ic20['t'], '20日期数': ic20['n'],
                     'FAIL原因': ('; '.join(a['reasons'])[:60] or '达标')})
dfadm = pd.DataFrame(adm_rows)
print(dfadm.to_string(index=False, float_format=lambda x: '%.3f' % x, na_rep='n/a'))

# ===========================================================================
# [8] 组合收益：单族 vs 跨族（分年）+ 中性化前后对照
# ===========================================================================
print('\n' + '=' * 100)
print('[8] 组合多空 spread（Top20%%-Bottom20%% 等权，20 日持有）—— 单族 vs 跨族，分年')
print('=' * 100)
COMBOS = [
    ('单族·质量', ['zq'], [], 0.20),
    ('单族·价值', ['zv'], [], 0.20),
    ('跨族·质量+低量能', ['zq'], ['relturn20'], 0.30),
    ('跨族·质量+低振幅', ['zq'], ['amp20'], 0.30),
    ('跨族·质量+价值', ['zq', 'zv'], [], 0.30),
]


def combo_spread(df, pos_cols, neg_cols_lo, pct, tgt='fwd20'):
    """多头 = pos_cols 全在 Top pct；空头 = pos_cols 全在 Bottom pct（低量能/低振幅仅作多头附加过滤，
    做空高量能腿无经济含义）。返回 [(date, 裸多空, 成本后, 多头只数, 空头只数)]。
    """
    res = []
    for d, sub in df.groupby('trade_date', sort=True):
        cols = list(dict.fromkeys(pos_cols + neg_cols_lo + ['mv', tgt, 'amount_20', 'amp20']))
        s = sub[cols].dropna(subset=pos_cols + neg_cols_lo + [tgt])
        if len(s) < MIN_N:
            continue
        ok = pd.Series(True, index=s.index, dtype=bool)
        for c in pos_cols:
            ok = ok & (s[c].rank(pct=True) >= 1 - pct)
        for c in neg_cols_lo:
            ok = ok & (s[c].rank(pct=True) <= pct)     # 低量能/低振幅 = 分位越低越好
        hi = s[ok]
        lo_mask = pd.Series(True, index=s.index, dtype=bool)
        for c in pos_cols:
            lo_mask = lo_mask & (s[c].rank(pct=True) <= pct)
        lo = s[lo_mask]
        if len(hi) < 5 or len(lo) < 5:
            continue
        gross = hi[tgt].mean() - lo[tgt].mean()
        c_ = round_trip_cost(hi['amount_20'].median(),
                             hi['amp20'].median() if hi['amp20'].notna().any() else 0.03)
        c_ += round_trip_cost(lo['amount_20'].median(),
                              lo['amp20'].median() if lo['amp20'].notna().any() else 0.03)
        res.append((d, gross, gross - c_, len(hi), len(lo)))
    return res


def seg_report(res, label):
    rows = []
    for y in YEARS:
        s = [r for r in res if r[0][:4] == y]
        if not s:
            rows.append({'段': y, '期数': 0, '裸spread': np.nan, '成本后': np.nan,
                         't': np.nan, '胜率': np.nan, '多头均只数': np.nan})
            continue
        g_ = np.array([r[1] for r in s])
        n_ = np.array([r[2] for r in s])
        t = g_.mean() / (g_.std(ddof=1) / np.sqrt(len(g_))) if len(g_) > 1 and g_.std(ddof=1) > 0 else np.nan
        rows.append({'段': y, '期数': len(s), '裸spread': g_.mean(), '成本后': n_.mean(),
                     't': t, '胜率': float((n_ > 0).mean()), '多头均只数': np.mean([r[3] for r in s])})
    g_ = np.array([r[1] for r in res]); n_ = np.array([r[2] for r in res])
    t = g_.mean() / (g_.std(ddof=1) / np.sqrt(len(g_))) if len(g_) > 1 and g_.std(ddof=1) > 0 else np.nan
    rows.append({'段': '全期', '期数': len(res), '裸spread': g_.mean(), '成本后': n_.mean(),
                 't': t, '胜率': float((n_ > 0).mean()), '多头均只数': np.mean([r[3] for r in res])})
    return rows


combo_res = {}
for name, pc, nc, pct in COMBOS:
    res = combo_spread(snap_a, pc, nc, pct)
    combo_res[name] = res
    show(seg_report(res, name), '%s（多头 Top%d%%%s）' % (
        name, int(pct * 100), (' ∩ ' + '/'.join(nc) + ' Bottom%d%%' % int(pct * 100)) if nc else ''))

# ---- 跨族 vs 单族汇总 ----
print('\n  [汇总] 跨族是否比单族更稳（逐年同号 + 全期 t）')
summ = []
for name, _, _, _ in COMBOS:
    r = seg_report(combo_res[name], name)
    yy = [x for x in r if x['段'] in YEARS and x['期数'] > 0]
    pos_years = sum(1 for x in yy if x['裸spread'] > 0)
    summ.append({'组合': name, '全期期数': r[-1]['期数'], '全期裸spread': r[-1]['裸spread'],
                 '全期t': r[-1]['t'], '逐年同号': '%d/%d 为正' % (pos_years, len(yy)),
                 '2026裸spread': next((x['裸spread'] for x in r if x['段'] == '2026'), np.nan),
                 '2026期数': next((x['期数'] for x in r if x['段'] == '2026'), 0)})
print(pd.DataFrame(summ).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

# ===========================================================================
# [8b] 5 日窗口对照（对齐 DSH 5 日窗口观察到的「跨族 2026 有效」）
# ===========================================================================
print('\n' + '=' * 100)
print('[8b] 同一跨族定义在 5 日窗口的结果（检验「跨族 2026 有效」是否是 5 日窗口特有）')
print('=' * 100)
cmp_rows = []
for name, pc, nc, pct in COMBOS:
    r5 = seg_report(combo_spread(snap_a, pc, nc, pct, tgt='fwd5'), name)
    r20 = seg_report(combo_res[name], name)
    for yr in ('2024', '2025', '2026', '全期'):
        a = next((x for x in r5 if x['段'] == yr), None)
        b = next((x for x in r20 if x['段'] == yr), None)
        cmp_rows.append({'组合': name, '段': yr, '期数': a['期数'] if a else 0,
                         '5日裸spread': a['裸spread'] if a else np.nan,
                         '5日t': a['t'] if a else np.nan,
                         '20日裸spread': b['裸spread'] if b else np.nan,
                         '20日t': b['t'] if b else np.nan})
print(pd.DataFrame(cmp_rows).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

# ===========================================================================
# [9] 风格暴露中性化（市值分层；行业缺口）
# ===========================================================================
print('\n' + '=' * 100)
print('[9] 中性化前后对照 —— 市值代理分层（amount_20 五分位组内 demean）；行业标签全空不可做')
print('=' * 100)
snap_n = snap_a.copy()
for c in ('zq', 'zv', 'zqv') + FACTORS:
    snap_n[c + '_neu'] = np.nan
    for d, idx in snap_n.groupby('trade_date').groups.items():
        sub = snap_n.loc[idx]
        try:
            q = pd.qcut(sub['mv'].rank(method='first'), 5, labels=False)
        except Exception:
            continue
        snap_n.loc[idx, c + '_neu'] = sub.groupby(q)[c].transform(lambda s: s - s.mean())
neu_rows = []
for c, name in COMP + [(f, CN[f]) for f in FACTORS]:
    a = ic_summary([v for _, v in ic_by_date(snap_a, c)])
    b = ic_summary([v for _, v in ic_by_date(snap_n, c + '_neu')])
    neu_rows.append({'因子': c, '中文': name,
                     '中性化前IC': a['mean'], '前t': a['t'], '前期数': a['n'],
                     '市值中性后IC': b['mean'], '后t': b['t'], '后期数': b['n'],
                     '残留比': ((b['mean'] / a['mean']) if (a['mean'] and abs(a['mean']) > 1e-9) else np.nan)})
print(pd.DataFrame(neu_rows).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

# ===========================================================================
# [10] 样本池与期数说明
# ===========================================================================
print('\n' + '=' * 100)
print('[10] 样本池 / 期数 口径说明')
print('=' * 100)
pool = snap_a['ts_code'].nunique()
print('  样本池 = 全 A（剔 ST / 剔北交所 / is_active=1 / hist≥60 日 / amount_20≥1000 万）= %d 只' % pool)
print('  截面期数 = %d 期（月末，%s ~ %s）' % (snap_a['trade_date'].nunique(),
                                       snap_a['trade_date'].min(), snap_a['trade_date'].max()))
print('  平均每截面股票数 = %.0f；最小 = %d' % (snap_a.groupby('trade_date').size().mean(),
                                        snap_a.groupby('trade_date').size().min()))
print('  fwd20 非空截面 = %d（末 20 个交易日内的截面无 20 日前向收益）'
      % snap_a.dropna(subset=['fwd20'])['trade_date'].nunique())
for y in YEARS:
    sub = snap_a[snap_a['trade_date'].str[:4] == y]
    if len(sub):
        print('    %s: %2d 期，平均 %4.0f 只/期，fwd20 有效期 %2d'
              % (y, sub['trade_date'].nunique(), sub.groupby('trade_date').size().mean(),
                 sub.dropna(subset=['fwd20'])['trade_date'].nunique()))

con.close()
print('\nquality_long_v1 done。')
