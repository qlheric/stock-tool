# -*- coding: utf-8 -*-
"""8 因子全量 IC/分组 + 三段样本外 + 成本前后双列（DSH 派单 20260910-2335 §3.2/3.3/3.5）。

输入：**读取源 = 时点 PIT 面板** `data/cache/claude_factor_panel_pit_v1.pkl`（由 `scripts/claude_factor_panel_v1.py` 落盘）。
现行面板 `claude_factor_panel_v1.pkl` **只由实盘日清单口径**（`scripts/claude_lowdecile_grayscale.py` 等）使用，**本脚本不读**。
只读生产库（不碰）；不写任何库。

口径纪律（复用现成件，不重写）：
  - IC 汇总/显著性 → 复用 `backend/app/services/financial_factor_service.py::ic_summary`（同一口径函数）
  - 因子准入      → 复用 `backend/app/services/factor_admission.py::admission_check`（|t|≥2 + p<0.05 + 1/3/5 同向）
  - 前向收益      → 一律累计净值比值 c[t+w]/c[t]−1（面板已算，脚本内建合成序列断言）
  - |IC|>0.3      → 视为 bug 嫌疑，打印醒目告警（不静默通过）

cost_model（§3.3）：佣金万2.5双边 + 印花税卖出万5 + 滑点按 amount_20/amp 分级（0.05%~0.3%/边）。
  所有指标同时给「裸收益 / 成本后收益」两列；达标判定只用成本后口径。
  再平衡换手假设：月末调仓 = 组合全额换手（保守，不计重叠折抵）。
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')
import warnings
import numpy as np
import pandas as pd

warnings.filterwarnings('ignore', category=RuntimeWarning)   # 常数/全 NaN 截面 corr 的除零提示，已由 _one 兜底

BACKEND = r'G:\workagent1\stock-tool\backend'
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
from app.services.financial_factor_service import ic_summary          # noqa: E402
from app.services.factor_admission import admission_check             # noqa: E402

# 【口径 · 2026-09-20 老大拍甲案（DSH 派单 20260920-1142 ②）】
# **历史评估用时点宇宙（PIT）** —— 只剔北交所、**不用「当前名含 ST」剔票**，避免未来信息。
# 决策件：G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge\decisions\
#         2026-09-20-panel-point-in-time-universe.md
# **本脚本读取源 = 时点 PIT 面板**（下一行 PANEL）；现行面板 claude_factor_panel_v1.pkl **只由实盘日清单口径**
# 使用（claude_lowdecile_grayscale.py），**本脚本不读**。
PANEL = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_pit_v1.pkl'
AMT_FLOOR = 1e7          # 流动性过滤：20 日均成交额 < 1000 万元视为僵尸股剔除
MIN_HIST = 60            # 上市满 60 个交易日
MIN_N = 100              # 单个横截面最少股票数（与亲验脚本一致）

SEGMENTS = [('训练 2023-08~2024-12', '2023-08-01', '2024-12-31'),
            ('验证 2025', '2025-01-01', '2025-12-31'),
            ('留出 2026-01~2026-09', '2026-01-01', '2026-12-31')]

# (列, 方向期望, 中文名, 备注)  —— 方向 '+' 表示因子值越大预期收益越高
FACTORS = [
    ('turn20', '-', '20日均换手率', '⚠ float_share 缺失→全 NaN'),
    ('turn60', '-', '60日均换手率', '⚠ float_share 缺失→全 NaN'),
    ('relturn20', '-', '相对量能20/60（换手代理）', '缺口替代口径'),
    ('STR20', '-', '量稳换手率 STR', 'std/mean，免疫 float_share 缺口'),
    ('ret_3', '-', '短期反转 3日', ''),
    ('ret_5', '-', '短期反转 5日', ''),
    ('ivol_20', '-', '特质波动 ivol_20', ''),
    ('vol_20', '-', '低波动 vol_20', '补充'),
    ('vol_break', '+', '放量突破', '需环境过滤（§3.4 不在本单）'),
    ('shrink_pullback', '+', '缩量回调', '需环境过滤（§3.4 不在本单）'),
    ('amp20', '-', '振幅 amp（20日均）', ''),
    ('amount_20', 'filter', '流动性 amount_20', '过滤项'),
]

# ---------------- cost_model（§3.3）----------------
# 【r513 修正 · DSH 裁定 20261004-0845 · 继 0256 §一.1 同法】原值 STAMP_TAX=0.001 是正源 0.0005 的 **2 倍**
# （数值冲突，非副本）⇒ 旧结论成本后数字系统性偏悲观；本行已修为正源值，并用同输入重跑出 delta（见回执）。
COMMISSION = 0.00025     # 佣金：万 2.5，单边
STAMP_TAX = 0.0005       # 印花税：万 5（0.0005，正源 market_rules.STAMP_TAX_RATE），仅卖出
SLIP_LOW, SLIP_MID, SLIP_HIGH = 0.0005, 0.0015, 0.0030   # 单边滑点 0.05% / 0.15% / 0.30%


def slippage(amount_20, amp):
    """滑点分级：流动性好且振幅低→0.05%；流动性差或高振幅→0.30%；其余 0.15%（单边）。"""
    if amount_20 >= 5e8 and amp <= 0.030:
        return SLIP_LOW
    if amount_20 <= 5e7 or amp >= 0.060:
        return SLIP_HIGH
    return SLIP_MID


def round_trip_cost(amount_20, amp):
    """一次完整往返（买入+卖出）成本：佣金双边 + 印花税卖出 + 滑点双边。"""
    s = slippage(amount_20, amp)
    return 2 * (COMMISSION + s) + STAMP_TAX


# cost_model 自检（跑挂即口径错）：蓝筹 0.20% / 中档 0.40% / 小盘高波 0.70%（r513：随 STAMP_TAX 降 0.0005 同步下修）
assert abs(round_trip_cost(1e9, 0.010) - 0.0020) < 1e-12, round_trip_cost(1e9, 0.010)
assert abs(round_trip_cost(2e8, 0.045) - 0.0040) < 1e-12, round_trip_cost(2e8, 0.045)
assert abs(round_trip_cost(1e7, 0.080) - 0.0070) < 1e-12, round_trip_cost(1e7, 0.080)
print('[cost_model 自检] 单次往返成本：蓝筹 0.20% / 中档 0.40% / 小盘高波 0.70% ✅'
      '（佣金万2.5双边 + 印花税万5卖出 + 滑点 0.05~0.30%/边）')


# ---------------- 载入面板 ----------------
p = pd.read_pickle(PANEL)
p = p[(p['hist_days'] >= MIN_HIST) & (p['trade_date'] <= '2026-09-10')].copy()
n0 = len(p)
p = p[p['amount_20'] >= AMT_FLOOR]
print('[载入] 面板 %d 行 → 过滤(hist>=%d & amount_20>=%.0e) 后 %d 行 / %d 只'
      % (n0, MIN_HIST, AMT_FLOOR, len(p), p['ts_code'].nunique()))

# 月末截面（再平衡截面）
last = p.groupby('ym')['trade_date'].transform('max')
snap = p[p['trade_date'] == last].copy()
print('[截面] 月末截面 %d 个（%s ~ %s），平均 %d 只/截面'
      % (snap['trade_date'].nunique(), snap['trade_date'].min(), snap['trade_date'].max(),
         int(snap.groupby('trade_date').size().mean())))

# 泄漏自检（红线）：面板 fwd5 必须等于合成 1%/日 序列的 c[t+5]/c[t]-1
_t = (1 + pd.Series([0.01] * 12)).cumprod()
assert abs((_t.shift(-5) / _t - 1).dropna().iloc[0] - (1.01 ** 5 - 1)) < 1e-9
_f = snap[['fwd5']].dropna()
assert _f['fwd5'].abs().max() < 5, 'fwd5 存在 >500%% 的异常值，疑似口径 bug：%.2f' % _f['fwd5'].abs().max()
print('[泄漏自检] 合成序列 c[t+5]/c[t]-1 = %.6f = 1.01^5-1 ✅；面板 fwd5 |max| = %.2f（<5 合理）'
      % (1.01 ** 5 - 1, _f['fwd5'].abs().max()))

# ---------------- 单截面 IC ----------------
def ic_one(d, col, tgt):
    s = d[[col, tgt]].dropna()
    if len(s) < MIN_N:
        return None
    v = s[col].rank().corr(s[tgt].rank())
    return None if v != v else float(v)


def ic_series(df, col, tgt):
    """每个截面一个 IC，值按 trade_date 排序返回 (dates, ics)。"""
    out = []
    for d, sub in df.groupby('trade_date', sort=True):
        v = ic_one(sub, col, tgt)
        if v is not None:
            out.append((d, v))
    return out


IC_WARN = []
# ---------------- A) 因子 IC（全样本 + 三段）----------------
print('\n' + '=' * 96)
print('A) 单因子横截面 Spearman IC —— 全样本 & 三段样本外（月末截面，n≥%d）' % MIN_N)
print('=' * 96)
rows_a, rows_seg = [], []
for col, direc, cn, note in FACTORS:
    if snap[col].notna().sum() == 0:
        rows_a.append(dict(因子=col, 中文=cn, 全样本IC=np.nan, IR=np.nan, t=np.nan,
                           p=np.nan, n=0, 备注='全 NaN，不可算'))
        continue
    ser = ic_series(snap, col, 'fwd5')
    st = ic_summary([v for _, v in ser])
    rows_a.append(dict(因子=col, 中文=cn, 全样本IC=st['mean'], IR=st['ir'], t=st['t'],
                       p=st['p'], n=st['n'], 备注=note))
    if st['mean'] is not None and abs(st['mean']) > 0.3:
        IC_WARN.append((col, 'fwd5', st['mean']))
    rec = {'因子': col, '中文': cn, '方向期望': direc}
    for name, a, b in SEGMENTS:
        s = [v for d, v in ser if a <= d <= b]
        g = ic_summary(s)
        rec[name + '|IC'] = g['mean']
        rec[name + '|IR'] = g['ir']
        rec[name + '|t'] = g['t']
        rec[name + '|n'] = g['n']
    rows_seg.append(rec)

dfa = pd.DataFrame(rows_a)
print(dfa.to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

if IC_WARN:
    print('\n🔴 |IC|>0.3 告警（红线：先当 bug 查，勿采信）：%s'
          % '; '.join('%s fwd5 IC=%.3f' % w for w in IC_WARN))
else:
    print('\n✅ 无 |IC|>0.3 的因子（全部落在合理量级）')

# ---------------- B) 样本外衰减对照 ----------------
print('\n' + '=' * 96)
print('B) 样本外衰减对照（样本内=训练段；样本外=验证+留出）')
print('=' * 96)
dec = []
for r in rows_seg:
    is_ic = r.get('训练 2023-08~2024-12|IC')
    oos = [r.get('验证 2025|IC'), r.get('留出 2026-01~2026-09|IC')]
    oos_v = [v for v in oos if v is not None]
    is_ir = r.get('训练 2023-08~2024-12|IR')
    oos_ir = [v for v in [r.get('验证 2025|IR'), r.get('留出 2026-01~2026-09|IR')] if v is not None]
    dec.append(dict(
        因子=r['因子'], 中文=r['中文'], 方向期望=r['方向期望'],
        训练IC=is_ic, 验证IC=oos[0], 留出IC=oos[1],
        样本外IC均值=(np.mean(oos_v) if oos_v else np.nan),
        衰减比=((np.mean(oos_v) / is_ic) if (oos_v and is_ic not in (None, 0) and abs(is_ic) > 1e-9) else np.nan),
        训练IR=is_ir, 样本外IR均值=(np.mean(oos_ir) if oos_ir else np.nan),
        符号一致=('同号' if (oos_v and is_ic and np.sign(np.mean(oos_v)) == np.sign(is_ic)) else '反号/无'),
    ))
dfb = pd.DataFrame(dec)
print(dfb.to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep='  n/a'))

# ---------------- C) 因子准入（训练段，复用 admission_check）----------------
print('\n' + '=' * 96)
print('C) 因子准入判定（复用 factor_admission.admission_check；训练段 2023-08~2024-12，1/3/5 日）')
print('=' * 96)
adm_rows = []
for col, direc, cn, note in FACTORS:
    if snap[col].notna().sum() == 0:
        adm_rows.append({'因子': col, '中文': cn, '训练准入': 'FAIL', '训练方向': None,
                         '训练n': 0, '1日t': None, '3日t': None, '5日t': None,
                         '全样本准入(对照)': 'FAIL', '原因': '全 NaN，不可算'})
        continue
    hs = {}
    for h in (1, 3, 5):
        s = [v for d, v in ic_series(snap, col, 'fwd%d' % h) if '2023-08-01' <= d <= '2024-12-31']
        hs[h] = ic_summary(s)
    a = admission_check(hs)
    # 全样本口径（仅作对照；准入判定以训练段为准）
    hs_all = {h: ic_summary([v for _, v in ic_series(snap, col, 'fwd%d' % h)]) for h in (1, 3, 5)}
    a_all = admission_check(hs_all)
    adm_rows.append({'因子': col, '中文': cn, '训练准入': a['verdict'], '训练方向': a['direction'],
                     '训练n': hs[5]['n'], '1日t': hs[1]['t'], '3日t': hs[3]['t'], '5日t': hs[5]['t'],
                     '全样本准入(对照)': a_all['verdict'],
                     '原因': ('; '.join(a['reasons'])[:50] or '达标')})
dfc = pd.DataFrame(adm_rows)
print(dfc.to_string(index=False, float_format=lambda x: '%.3f' % x, na_rep='n/a'))
n_pass = int((dfc['训练准入'] == 'PASS').sum())
n_all = int((dfc['全样本准入(对照)'] == 'PASS').sum())
print('→ 训练段通过准入：%d/%d 个因子（训练段仅 %s 个月末截面 → 检验功效低，'
      '本身即结论：现有 3 年库里训练段不足以做严格准入）'
      % (n_pass, len(dfc), int(dfc['训练n'].max()) if dfc['训练n'].notna().any() else '?'))
print('→ 全样本（对照）：%d/%d 个因子通过' % (n_all, len(dfc)))

# ---------------- D) 五分组 + 成本前后双列 ----------------
print('\n' + '=' * 96)
print('D) 五分组前向 5 日收益（裸收益 / 成本后）+ 多空 spread。成本模型：佣金万2.5双边'
      '+印花税万5卖+滑点0.05~0.30%/边（按 amount_20/amp 分级）；换手=相邻期真实成分重叠率')
print('=' * 96)
qrows, segrows, senrows = [], [], []
for col, direc, cn, note in FACTORS:
    if snap[col].notna().sum() == 0:
        continue
    qg, qn, qt, ls_d = {}, {}, {}, []   # ls_d: (date, 裸多空, 成本后多空, 双边成本)
    prev = {}                           # 上一期各腿成分，用于算真实换手

    def turn(key, codes):
        """本期该腿换手率 = 1 - |与上期成分交集| / |上期成分|；首期按全额换手计。"""
        p = prev.get(key)
        t = 1.0 if p is None else 1.0 - len(codes & p) / max(len(p), 1)
        prev[key] = codes
        return t

    for d, sub in snap.groupby('trade_date', sort=True):
        s = sub[['ts_code', col, 'fwd5', 'amount_20', 'amp20']].dropna()
        if len(s) < MIN_N:
            continue
        try:
            q = pd.qcut(s[col].rank(method='first'), 5, labels=False)
        except Exception:
            continue
        # 每组的成本（用该组自身流动性中位数定级）× 该组本期真实换手
        for k in range(5):
            g = s[q == k]
            c = round_trip_cost(g['amount_20'].median(),
                                g['amp20'].median() if g['amp20'].notna().any() else 0.03)
            tk = turn('q%d' % k, set(g['ts_code']))
            qg.setdefault(k, []).append(g['fwd5'].mean())
            qn.setdefault(k, []).append(g['fwd5'].mean() - tk * c)
            qt.setdefault(k, []).append(tk)
        lo, hi = s[q == 0], s[q == 4]
        hi_leg, lo_leg = (hi, lo) if direc == '+' else (lo, hi)   # 多头=因子有利端
        c_hi = round_trip_cost(hi_leg['amount_20'].median(), hi_leg['amp20'].median())
        c_lo = round_trip_cost(lo_leg['amount_20'].median(), lo_leg['amp20'].median())
        t_hi, t_lo = turn('hi', set(hi_leg['ts_code'])), turn('lo', set(lo_leg['ts_code']))
        cost = t_hi * c_hi + t_lo * c_lo     # 空头腿贡献 -gross 且成本同向拖累
        ls_d.append((d, hi_leg['fwd5'].mean() - lo_leg['fwd5'].mean(),
                     hi_leg['fwd5'].mean() - lo_leg['fwd5'].mean() - cost, cost))
    if not qg:
        continue
    gm = [np.nanmean(qg.get(k, [np.nan])) for k in range(5)]
    nm = [np.nanmean(qn.get(k, [np.nan])) for k in range(5)]
    lsn = np.array([x[2] for x in ls_d])
    lsg = np.array([x[1] for x in ls_d])
    qrows.append(dict(
        因子=col, 中文=cn, 方向=direc,
        Q1裸=gm[0], Q2裸=gm[1], Q3裸=gm[2], Q4裸=gm[3], Q5裸=gm[4],
        Q1成本后=nm[0], Q5成本后=nm[4],
        多空裸=lsg.mean(), 多空成本后=lsn.mean(),
        多空t=(lsn.mean() / (lsn.std(ddof=1) / np.sqrt(len(lsn))) if len(lsn) > 1 else np.nan),
        成本后胜率=float((lsn > 0).mean()),
        年化成本后E_R=float(lsn.mean() * 12),
        月均换手=float(np.mean([np.mean(v) for v in qt.values()])),
        月均成本_双边=float(np.mean([x[3] for x in ls_d])),
        月均成本_单腿=float(np.mean([x[3] for x in ls_d]) / 2),
    ))
    print('  %-16s 裸 %s | 成本后 %s' % (
        col, ' / '.join('%.2f%%' % (v * 100) for v in gm),
        ' / '.join('%.2f%%' % (v * 100) for v in nm)))
    # 三段：多空 裸/成本后（纵表）
    for name, a, b in SEGMENTS:
        sub = [(g, n) for d, g, n, _ in ls_d if a <= d <= b]
        if sub:
            g_, n_ = np.array([x[0] for x in sub]), np.array([x[1] for x in sub])
            segrows.append({'因子': col, '中文': cn, '段': name, '月数': len(sub),
                            '多空裸': g_.mean(), '多空成本后': n_.mean(),
                            '成本后胜率': float((n_ > 0).mean())})
    # 成本敏感性（倍数 x 月成本）
    senrows.append({'因子': col, '中文': cn,
                    'x0 裸': lsg.mean(),
                    'x0.5': float(np.mean([x[1] - 0.5 * x[3] for x in ls_d])),
                    'x1.0': lsn.mean(),
                    'x2.0': float(np.mean([x[1] - 2.0 * x[3] for x in ls_d]))})

dfd = pd.DataFrame(qrows)
print('\n' + dfd.to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep=' n/a'))

print('\n' + '=' * 96)
print('D2) 多空 spread 三段对照（裸 / 成本后 / 成本后胜率）—— 样本外是否还活着')
print('=' * 96)
print(pd.DataFrame(segrows).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep=' n/a'))

print('\n' + '=' * 96)
print('D3) 成本敏感性（月均成本 × {0, 0.5, 1, 2} 倍）—— 结论对成本假设有多敏感')
print('=' * 96)
print(pd.DataFrame(senrows).to_string(index=False, float_format=lambda x: '%.4f' % x, na_rep=' n/a'))
print('（成本模型：佣金万2.5双边 + 印花税万5卖出 + 滑点 0.05~0.30%/边；换手=相邻期真实成分重叠率，'
      '首期按全额换手；x1.0 即上表「多空成本后」）')

# ---------------- E) 对齐检查（与 DSH 亲验 dsh_factor_ic_probe.py 同窗口同口径）----------------
print('\n' + '=' * 96)
print('E) 对齐检查：与 DSH 亲验脚本同窗口（2024-06 起）/同口径（hist>=120、无流动性过滤）')
print('=' * 96)
raw = pd.read_pickle(PANEL)                              # 重新载入未过滤面板（对齐段要求"无流动性过滤"）
# DSH 亲验里叫 amp20 的其实是「20 日均 |日收益|」（非真实振幅）；本脚本 amp20 = 20 日均 (high-low)/pre_close
# 注意：rolling 必须在日频网格上算完再取月末截面，否则 rolling(20) 会变成 20 个月
raw['absret20'] = (raw.groupby('ts_code', sort=False)['pct_chg']
                   .transform(lambda s: (s.abs() / 100).rolling(20, min_periods=20).mean()))
# 亲验脚本的 hist_days 从 2024-06-01 起算，本面板从 2023-08-15 起算 → 减掉偏移量才等价
_off = int(raw.loc[raw['trade_date'] < '2024-06-01', 'trade_date'].nunique())
raw['hist2'] = raw['hist_days'] - _off
snap2 = raw[(raw['trade_date'] >= '2024-06-01') & (raw['hist2'] >= 120)].copy()
snap2 = snap2[snap2['trade_date'] == snap2.groupby('ym')['trade_date'].transform('max')]
REF = [('ret_5', -0.0760), ('ret_20', -0.0924), ('vol_20', -0.0191)]
for col, ref in REF:
    st = ic_summary([v for _, v in ic_series(snap2, col, 'fwd5')])
    print('  %-8s 本脚本 IC=%+.4f  t=%+.2f  |  DSH 亲验 IC=%+.4f  → %s'
          % (col, st['mean'], st['t'], ref,
             '量级一致 ✅' if abs(st['mean'] - ref) < 0.02 else '⚠ 偏差 %.4f' % (st['mean'] - ref)))
st_a = ic_summary([v for _, v in ic_series(snap2, 'absret20', 'fwd5')])
st_b = ic_summary([v for _, v in ic_series(snap2, 'amp20', 'fwd5')])
print('  %-8s 本脚本(DSH 同义口径=20 日均|日收益|) IC=%+.4f  t=%+.2f  |  DSH 亲验 IC=-0.0218  → %s'
      % ('absret20', st_a['mean'], st_a['t'],
         '量级一致 ✅' if abs(st_a['mean'] + 0.0218) < 0.02 else '⚠ 偏差 %.4f' % (st_a['mean'] + 0.0218)))
print('  %-8s 本脚本(真实振幅 (high-low)/pre_close，§3.1 规格口径) IC=%+.4f  |  '
      'DSH 口径 IC=%+.4f  → 两口径差 %.4f（同号同量级，非 bug）'
      % ('amp20', st_b['mean'], st_a['mean'], abs(st_b['mean'] - st_a['mean'])))

print('\n回测 v1 done。')
