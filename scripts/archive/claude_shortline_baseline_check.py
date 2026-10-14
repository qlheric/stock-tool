# -*- coding: utf-8 -*-
"""基线复现自检：D 纯低量能 + H3/止损−10%，对照 DSH 锁档表（valid 47.9% / 1.85 / +1.13%）。"""
import sys
sys.stdout.reconfigure(encoding='utf-8')   # Windows 控制台默认 GBK，不重设会 UnicodeEncodeError
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
from claude_shortline_core import load_panel, exits_for, summarise, COST, TOPN
from app.services.regime_service import position_scale

P = load_panel()
k = P['k']
TRAIN_END = '2025-06-30'

# 每个调仓日的候选池（与参数无关，先缓存）
cache = []
for d in P['rebal']:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200:
        continue
    cache.append((d, snap.sort_values('turn_proxy')['ts_code'].head(TOPN).tolist(), P['state_of'].get(d)))
print('调仓日 %d 个（候选池 >=200）' % len(cache))

def ev(gate_mode=None, stop=-0.10, hold=3, cap=None):
    per = {'train': [], 'valid': []}
    tr = {'train': [], 'valid': []}
    for d, picks, st in cache:
        if gate_mode and position_scale(st, gate_mode) == 0:
            continue
        ex = exits_for(P, picks, d, stop, hold)
        if not ex:
            continue
        seg = 'train' if d <= TRAIN_END else 'valid'
        per[seg].append(float(sum(ex) / len(ex)))
        tr[seg] += ex
    out = {}
    for seg in ('train', 'valid'):
        out[seg] = summarise(per[seg], tr[seg])
    return out

print('\n=== 对照 DSH 锁档（短线 H3 / 止损 −10% / 成本 0.2%）===')
for label, mode in [('全时段（无闸门）', None), ('闸门 strict（剔冰点+退潮）', 'strict'),
                    ('闸门 ice_only（只剔冰点）', 'ice_only')]:
    r = ev(gate_mode=mode)
    print('\n[%s]' % label)
    print('  %-6s %5s %6s %8s %8s %9s %9s %9s' % ('段', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%'))
    for seg, name in (('train', 'train'), ('valid', 'valid')):
        x = r[seg]
        if not x['n']:
            print('  %-6s %5d' % (name, 0)); continue
        print('  %-6s %5d %6d %8.1f %8.2f %9.3f %9.1f %9.1f' % (
            name, x['n'], x['trades'], x['wr'], x['payoff'], x['er'], x['cum'], x['dd']))
print('\nDSH 锁档参考：valid 47.9% / 1.85 / +1.13%（gated strict，cap=0.80，H3/−10%）')
