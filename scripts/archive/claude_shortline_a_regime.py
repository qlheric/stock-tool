# -*- coding: utf-8 -*-
"""任务 (a) 环境收窄分支回测 —— 「只在某些情绪态开仓」值不值？

DSH 派单 `PENDING-ISSUE-20260911-0830-claude-shortline-ab` 的 (a) 分支：
把已知有效的**选股口径 D**（纯低量能 turn_proxy 最小 20 只）固定住，只动**开仓环境闸门**，
看「环境收窄」能不能把短线逐笔胜率推到 50%。

── 固定口径（与 DSH 锁档脚本 / claude_shortline_core 逐条对齐，保证可比）──
  池子     stock_basic.is_active=1，剔 ST（按**当前**名，局限见报告）、剔北交所 .BJ
  复权     kline_daily.adj_factor 全为 1.0（实测），只能按**原始价**判止损 → 已知天花板
  选股     每调仓日候选池 = hist_days>=120 且 len>=200；取 turn_proxy 最小的 TOPN=20，等权
  调仓     每 5 交易日（`dates[60::5]`），调仓日 2024-08-27 ~ 2026-09-04（预热 60 日）
  退出     固定止损 −10%，持有 3 日，无止盈/无移动止损
  成本     双向 0.2%（exit_rules.exit_return 单点实现，已含在 exit_ret 内）
  四态     regime_service.rolling_regime_series（滚动分位 250 / min_periods 60，**反前视**）
  train    调仓日 <= 2025-06-30 ｜ valid = 之后

── 本脚本回答的 5 个问题 ──
  1. 三档对照：全时段开仓 / 仅冰点开仓 / 冰点+退潮开仓（= strict 闸门的反面）
  2. 🔴 样本量：冰点在 99 个调仓日里占几期？valid 期数<15 或笔数<100 → 显式判「不可用」
  3. 稳�性 1：换预热窗口重建面板（start=2023-08-15，调仓日栅格整体平移）看方向是否一致（项目坑 #27）
  4. 稳健性 2：全样本分位判四态（用了未来信息）vs 滚动分位，量化判定差异（反前视自检）
  5. 逐态分解：冰点/退潮/复苏/高潮各自单独开仓的表现

运行命令（Windows cmd，必须在 backend 目录下跑以保证 app.* 可导入）：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe ..\\scripts\\claude_shortline_a_regime.py > ..\\logs\\claude_shortline_a.log 2>&1

只读 data/stock_tool.db，不写库、不改 backend/app/ 下任何文件。
"""
from __future__ import annotations

import gc
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')       # Windows 控制台默认 GBK，不重设会 UnicodeEncodeError
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
sys.path.insert(0, r'G:\workagent1\stock-tool\backend')

from claude_shortline_core import load_panel, exits_for, summarise, TOPN, COST  # noqa: E402
from app.services.regime_service import (                                       # noqa: E402
    DailyMarketStat, full_sample_regime_series, position_scale)

TRAIN_END = '2025-06-30'
STOP, HOLD = -0.10, 3
TXT = r'G:\workagent1\stock-tool\logs\claude_shortline_a.txt'

# 中文乱码防呆：stdout 重定向到文件时 Windows 会按 GBK 落盘，故同时往 utf-8 文本里抄一份
_f = open(TXT, 'w', encoding='utf-8')
_stdout = sys.stdout


class _Tee:
    def write(self, s):
        _stdout.write(s)
        _f.write(s)
        return len(s)

    def flush(self):
        _stdout.flush()
        _f.flush()


sys.stdout = _Tee()

# 样本量红线（< 红线即判「不可用」，不许硬下结论）
MIN_PERIODS, MIN_TRADES = 15, 100
ALL_STATES = ('冰点', '退潮', '复苏', '高潮')


# ── 面板 → 调仓日缓存（每个调仓日的 20 只票 + 当日四态）────────────────

def build_cache(P):
    k = P['k']
    cache = []
    for d in P['rebal']:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
        if len(snap) < 200:
            continue
        picks = snap.sort_values('turn_proxy')['ts_code'].head(TOPN).tolist()
        cache.append((d, picks, P['state_of'].get(d)))
    return cache


def run(P, cache, keep):
    """按 keep(state)->bool 过滤调仓日，逐期跑一遍，返回 train/valid 两段汇总。"""
    per, tr = {'train': [], 'valid': []}, {'train': [], 'valid': []}
    for d, picks, st in cache:
        if not keep(st):
            continue
        ex = exits_for(P, picks, d, STOP, HOLD)
        if not ex:
            continue
        seg = 'train' if d <= TRAIN_END else 'valid'
        per[seg].append(sum(ex) / len(ex))          # 期层面：等权组合收益
        tr[seg] += ex                               # 笔层面
    return {seg: summarise(per[seg], tr[seg]) for seg in ('train', 'valid')}


def flag(seg, x):
    """样本量红线标注。"""
    if not x['n']:
        return '  ← 无样本'
    if seg == 'valid' and (x['n'] < MIN_PERIODS or x['trades'] < MIN_TRADES):
        return '  ← 🔴样本不足、结论不可用'
    return ''


def show(title, res, detail=True):
    print('\n[%s]' % title)
    print('  %-6s %5s %6s %8s %8s %9s %9s %9s' % ('段', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%'))
    for seg in ('train', 'valid'):
        x = res[seg]
        if not x['n']:
            print('  %-6s %5d%s' % (seg, 0, '  ← 无样本' if detail else ''))
            continue
        pay = '   n/a' if x['payoff'] is None else '%6.2f' % x['payoff']
        print('  %-6s %5d %6d %8.1f %8s %9.3f %9.1f %9.1f%s' % (
            seg, x['n'], x['trades'], x['wr'], pay, x['er'], x['cum'], x['dd'],
            flag(seg, x) if detail else ''))


def state_counts(cache):
    c = {}
    for _, _, st in cache:
        c[st] = c.get(st, 0) + 1
    return c


def count_line(cache):
    c = state_counts(cache)
    return ' ｜ '.join('%s %d 期' % (k if k else 'None(样本不足)', c[k]) for k in
                       list(ALL_STATES) + [None] if k in c)


# ── 主流程 ──────────────────────────────────────────────────────────────

t0 = time.time()
print('=' * 78)
print('任务 (a) 环境收窄分支回测 ｜ D 纯低量能 TOP20 ｜ H3 止损−10% 成本0.2%')
print('=' * 78)

P = load_panel()
cache = build_cache(P)
print('\n调仓日总数 %d ｜ 候选池>=200 的可用调仓日 %d' % (len(P['rebal']), len(cache)))
print('可用调仓日四态分布：%s' % count_line(cache))
none_days = [d for d in P['rebal'] if P['state_of'].get(d) is None]
print('四态为 None（预热不足，闸门保守放行）的调仓日：%d 期 %s' % (
    len(none_days), '（前 %d 期）' % len(none_days) if none_days else ''))

GATES = [
    ('全时段开仓（无闸门，None 放行）', lambda st: True),
    ('仅冰点开仓', lambda st: st == '冰点'),
    ('冰点+退潮开仓（strict 闸门的反面）', lambda st: st in ('冰点', '退潮')),
]

print('\n' + '=' * 78)
print('① 三档对照（train=<=2025-06-30 ｜ valid=之后）')
print('=' * 78)
main = {}
for name, keep in GATES:
    main[name] = run(P, cache, keep)
    show(name, main[name])

# ── 基线复现自检（对不上就别往下信）──────────────────────────────────
print('\n' + '=' * 78)
print('①b 基线复现自检（对照 DSH 锁档表）')
print('=' * 78)
base_all = main['全时段开仓（无闸门，None 放行）']
base_gate = run(P, cache, lambda st: position_scale(st, 'strict') > 0)   # 剔冰点+退潮
show('闸门 strict（剔冰点+退潮，= position_scale(strict)>0）', base_gate)
EXP = {('all', 'train'): (52.8, 1.41, 1.075), ('all', 'valid'): (51.5, 1.48, 0.928),
       ('gate', 'train'): (50.0, 1.68, 1.318), ('gate', 'valid'): (47.9, 1.85, 1.130)}
ok = True
for tag, res in (('all', base_all), ('gate', base_gate)):
    for seg in ('train', 'valid'):
        x = res[seg]
        e_wr, e_pf, e_er = EXP[(tag, seg)]
        hit = abs(x['wr'] - e_wr) < 0.15 and abs(x['payoff'] - e_pf) < 0.02 and abs(x['er'] - e_er) < 0.01
        ok &= hit
        print('  %-5s %-5s 实测 %.1f%%/%.2f/%+.3f%% ｜ 锁档 %.1f%%/%.2f/%+.3f%% ｜ %s' % (
            tag, seg, x['wr'], x['payoff'], x['er'], e_wr, e_pf, e_er, 'PASS' if hit else 'FAIL'))
print('  基线复现：%s' % ('✅ PASS（后续数字可信）' if ok else '❌ FAIL（数字不可信，先查口径）'))

# ── ② 样本量红线 ────────────────────────────────────────────────────────
print('\n' + '=' * 78)
print('② 🔴 样本量核查')
print('=' * 78)
tot = len(P['rebal'])
for st in ALL_STATES:
    n = sum(1 for d in P['rebal'] if P['state_of'].get(d) == st)
    ntr = sum(1 for d in P['rebal'] if P['state_of'].get(d) == st and d <= TRAIN_END)
    nva = n - ntr
    print('  %-4s 全部 %2d/%d 期 (%.0f%%) ｜ train %2d 期 ｜ valid %2d 期%s' % (
        st, n, tot, 100.0 * n / tot, ntr, nva, '   ← valid 期数 < %d' % MIN_PERIODS if nva < MIN_PERIODS else ''))
for name, _ in GATES:
    for seg in ('train', 'valid'):
        x = main[name][seg]
        if x['n'] and (seg == 'train' or x['n'] >= MIN_PERIODS) and x['trades'] >= MIN_TRADES:
            continue
        if x['n']:
            print('  🔴 [%s] %s：期数 %d / 笔数 %d → 样本不足、结论不可用' % (name, seg, x['n'], x['trades']))

# ── ⑤ 逐态分解 ──────────────────────────────────────────────────────────
print('\n' + '=' * 78)
print('⑤ 逐态分解（四态各自单独开仓，另附 None 日）')
print('=' * 78)
for st in ALL_STATES:
    show('仅 %s 开仓' % st, run(P, cache, lambda s, _st=st: s == _st))
if any(d for d in P['rebal'] if P['state_of'].get(d) is None):
    show('仅 None（预热不足）开仓', run(P, cache, lambda st: st is None))

# ── ④ 稳健性 2：全样本分位（用了未来信息）vs 滚动分位 ─────────────────
print('\n' + '=' * 78)
print('④ 稳健性 2：全样本分位 vs 滚动分位（反前视自检）')
print('=' * 78)
stats = [DailyMarketStat(trade_date=r.trade_date, limit_up=int(r.limit_up),
                         adv=int(r.adv), dec=int(r.dec)) for r in P['daily'].itertuples()]
fs_state = {x['trade_date']: x['state'] for x in full_sample_regime_series(stats)}
diff = [(d, P['state_of'].get(d), fs_state.get(d)) for d in P['rebal']
        if P['state_of'].get(d) != fs_state.get(d)]
print('在 %d 个调仓日上，滚动分位与全样本分位判定%s的有 %d 期（%.0f%%）' % (
    tot, '不同' if diff else '完全相同', len(diff), 100.0 * len(diff) / tot))
for d, a, b in diff[:20]:
    print('    %s  滚动=%-4s 全样本=%-4s' % (d, a, b))
if len(diff) > 20:
    print('    ...（共 %d 期，仅列前 20）' % len(diff))
fs_cache = [(d, picks, fs_state.get(d)) for d, picks, _ in cache]
print('\n全样本分位口径下的三档（对照用，⚠️ 含未来信息，不可作为决策依据）')
print('调仓日四态分布：%s' % count_line(fs_cache))
for name, keep in GATES:
    show('[全样本分位] ' + name, run(P, fs_cache, keep))

del P, cache, fs_cache
gc.collect()
print('\n[内存] 主面板已释放，准备重建预热窗口面板（%.0fs）' % (time.time() - t0))

# ── ③ 稳健性 1：换预热窗口重建面板 ─────────────────────────────────────
print('\n' + '=' * 78)
print('③ 稳健性 1：预热窗口敏感（start=2023-08-15 重建面板，调仓日栅格整体平移）')
print('=' * 78)
P2 = load_panel(start='2023-08-15')
cache2 = build_cache(P2)
print('调仓日总数 %d（%s ~ %s）｜ 可用 %d ｜ 四态分布：%s' % (
    len(P2['rebal']), P2['rebal'][0], P2['rebal'][-1], len(cache2), count_line(cache2)))
tot2 = len(P2['rebal'])
for st in ALL_STATES:
    n = sum(1 for d in P2['rebal'] if P2['state_of'].get(d) == st)
    print('  %-4s %2d/%d 期 (%.0f%%)' % (st, n, tot2, 100.0 * n / tot2))
for name, keep in GATES:
    show('[预热2023-08-15] ' + name, run(P2, cache2, keep))
print('\n方向一致性判读（胜率 与 E(R) 分开判，两轴可反向）：')
for name, keep, r1 in ([(n, k, main[n]['valid']) for n, k in GATES] +
                       [('strict闸门(剔冰点+退潮)', lambda st: position_scale(st, 'strict') > 0,
                         base_gate['valid'])]):
    r2 = run(P2, cache2, keep)['valid']
    if not r1['n'] or not r2['n']:
        print('  %-26s 两版都无有效 valid 样本 → 无法比较' % name); continue
    sgn = (lambda v: 1 if v > 0 else -1)
    print('  %-26s 胜率 %.1f%% → %.1f%% (%s) ｜ E(R) %+.3f%% → %+.3f%% (%s)%s' % (
        name, r1['wr'], r2['wr'], '同向' if (r1['wr'] - 50) * (r2['wr'] - 50) >= 0 else '反向',
        r1['er'], r2['er'], '同向' if sgn(r1['er']) == sgn(r2['er']) else '🔴反向',
        '  ← 🔴样本不足' if min(r1['trades'], r2['trades']) < MIN_TRADES else ''))

print('\n总耗时 %.0fs ｜ utf-8 明细已写 %s' % (time.time() - t0, TXT))
print('=' * 78)
sys.stdout = _stdout
_f.close()
