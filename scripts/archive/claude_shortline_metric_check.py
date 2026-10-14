# -*- coding: utf-8 -*-
"""口径疑点核对：DSH 表里「短线 35.6%（锁定参数 47.9%）」的 35.6% 是哪个指标？

试算若干个候选指标，看哪个 ≈ 35.6%，避免报告里留口径含糊。
候选：①期胜率(每调仓日平均净收益>0 的比例) ②累计为负的月份占比 ③滚动窗口胜率
"""
import sys
import numpy as np
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
from claude_shortline_core import load_panel, exits_for, COST, TOPN
from app.services.regime_service import position_scale

P = load_panel()
k = P['k']
cache = []
for d in P['rebal']:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200:
        continue
    cache.append((d, snap.sort_values('turn_proxy')['ts_code'].head(TOPN).tolist(), P['state_of'].get(d)))
print('评估调仓日 %d 个' % len(cache))

for label, mode in [('全时段', None), ('strict 闸门', 'strict')]:
    per = []
    trades = []
    for d, picks, st in cache:
        if mode and position_scale(st, mode) == 0:
            continue
        ex = exits_for(P, picks, d, -0.10, 3)
        if not ex:
            continue
        per.append(float(np.mean(ex))); trades += ex
    per = np.array(per); trades = np.array(trades)
    nav = np.cumprod(1 + per)
    print('\n[%s] 期数 %d ｜ 笔数 %d' % (label, len(per), len(trades)))
    print('  逐笔胜率        %.1f%%   ← 锁定参数口径' % (100 * (trades > 0).mean()))
    print('  期胜率(净>0)    %.1f%%' % (100 * (per > 0).mean()))
    print('  E(R)净/期       %.3f%%' % (100 * per.mean()))
    print('  累计            %.1f%%' % (100 * (nav[-1] - 1)))
    # 按月聚合的月度胜率
    md = {}
    for d, r in zip([d for d, _, _ in cache][:len(per)] if mode is None else
                    [d for d, _, st in cache if not (mode and position_scale(st, mode) == 0)][:len(per)], per):
        md.setdefault(d[:7], []).append(r)
    mret = {m: float(np.prod(1 + np.array(v)) - 1) for m, v in md.items()}
    print('  月度胜率(月净>0) %.1f%% （%d 个月）' % (
        100 * np.mean([1 if v > 0 else 0 for v in mret.values()]), len(mret)))
print('\n判读：若某指标 ≈ 35.6%，即 DSH 表里「短线 35.6%」用的是该口径而非逐笔胜率。')
