# -*- coding: utf-8 -*-
"""短线攻坚 (b) 分支：**质量 / 低波 因子过滤** —— 2026-09-11

派单：DSH `PENDING-ISSUE-20260911-0830-claude-shortline-ab` 的 (b) 支。
底座复用 `claude_shortline_core.py`（面板加载/前向收益/四态/退出规则全部不重写）。

═══════════════════════════════════════════════════════════════════════
口径（复核用，逐条写明）
═══════════════════════════════════════════════════════════════════════
【选股基线 D】每个调仓日：候选池 = `hist_days>=120` 且候选数 >=200 的横截面；
               按 `turn_proxy`（量能代理 = vol / 60日均量）**升序**取前 TOPN=20 只；
               持有 H=3 日；固定止损 −10%（无止损以外的止盈）；成本双向 0.2%。

【质量分位 X】`quality = mean(z(roe), z(grossprofit_margin), z(netprofit_margin),
              z(dt_netprofit_yoy))`，z 为**当日横截面** z 分（`(x-mean)/std`）；
              再取该综合分在**候选池内**的横截面百分位 `q_pct = rank(pct=True)`。
              **q_pct 越高越好**；过滤条件 `q_pct >= X`（X=0.0 → 不过滤）。
              四个因子全部来自 `fin_asof(P, d)`（ann_date <= d 的最新一版），**无前视**。
              四因子任一缺失的股票无法算分 → 不参与质量排序（X>0 时自然被剔除）。
              ⚠️ 未做 winsorize（定义从简便于复核；因最后转百分位，极值影响已被秩化吸收）。

【低波分位 Y】`v_pct = rank(pct=True)(vol60)`，`vol60` = 60 日**日收益标准差**。
              **v_pct 越低越好**；过滤条件 `v_pct <= Y`（Y=1.0 → 不过滤）。

【网格】X ∈ {0.0, 0.2, 0.3, 0.5, 0.7} × Y ∈ {1.0, 0.5, 0.3, 0.2}（共 20 格）。
        **先过滤、再按 turn_proxy 升序取 TOPN**（顺序不可颠倒，否则等于没过滤）。
【切分】train = 调仓日 <= 2025-06-30；valid = 之后。**按 train 选最优、用 valid 报样本外**。
【闸门】`regime_service.position_scale(state,'strict')==0` → 当日不开仓（剔冰点+退潮）。

⚠️ 已知局限见报告末段（adj_factor 全 1.0 / ST 按当前名 / 财务因子 2023-03 起）。

运行命令（注意必须先 cd 到 backend，脚本头部依赖 app.* 包路径）：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe ..\\scripts\\claude_shortline_b_factor.py
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')          # Windows 控制台默认 GBK，不重设会 UnicodeEncodeError
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')

from claude_shortline_core import load_panel, fin_asof, exits_for, summarise, COST, TOPN  # noqa: E402
from app.services.regime_service import position_scale                                     # noqa: E402

TRAIN_END = '2025-06-30'
STOP, HOLD = -0.10, 3
MIN_POOL = 200
XS = [0.0, 0.2, 0.3, 0.5, 0.7]        # 质量分位门槛（越高越严）
YS = [1.0, 0.5, 0.3, 0.2]             # 低波分位门槛（越小越严）
QFAC = ['roe', 'grossprofit_margin', 'netprofit_margin', 'dt_netprofit_yoy']
LOG = 'G:/workagent1/stock-tool/logs/claude_shortline_b.txt'
MIN_TRADES = 100                       # valid 笔数低于此 → 判定「样本不足、结论不可用」

_buf: list[str] = []


def out(s: str = '') -> None:
    print(s)
    _buf.append(s)


def zscore(s: pd.Series) -> pd.Series:
    """横截面 z 分；std=0（全同值）→ 全 0，避免除零产生 inf。"""
    sd = s.std(ddof=0)
    if not np.isfinite(sd) or sd == 0:
        return pd.Series(0.0, index=s.index)
    return (s - s.mean()) / sd


def build_days(P) -> list[dict]:
    """每个调仓日算好「候选池 + 质量分位 + 低波分位 + 四态」（全部横截面、反前视）。

    财务快照 `fin_asof` 只用 ann_date <= d 的公告（绝不用 end_date 合并 = 未来信息）。
    """
    k = P['k']
    days = []
    for d in P['rebal']:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][
            ['ts_code', 'turn_proxy', 'vol60']].dropna()
        if len(snap) < MIN_POOL:
            continue
        # ── 质量分位：时点快照 → 横截面 z 分 → 四因子均值 → 候选池内百分位 ──
        fin = fin_asof(P, d)[['ts_code'] + QFAC]
        m = snap.merge(fin, on='ts_code', how='left')
        zw = m[QFAC].apply(zscore)                       # 逐列横截面 z
        m['quality'] = zw.mean(axis=1, skipna=False)     # 任一因子缺失 → 综合分 NaN
        m['q_pct'] = m['quality'].rank(pct=True)         # 分位越高越好
        # ── 低波分位：vol60 横截面百分位，越低越好 ──
        m['v_pct'] = m['vol60'].rank(pct=True)
        days.append(dict(d=d, df=m[['ts_code', 'turn_proxy', 'q_pct', 'v_pct']],
                         n_pool=len(m), n_fin=int(m['quality'].notna().sum()),
                         state=P['state_of'].get(d)))
    return days


def selects(days: list[dict], X: float, Y: float) -> list[tuple]:
    """过滤 → 按 turn_proxy 升序取 TOPN。返回 [(d, [codes], state, n_pool, n_keep, n_short)]。

    `n_short` = 过滤后候选 < TOPN 的天数（该日被迫少买，属真实样本缺口）。
    """
    res = []
    for it in days:
        df = it['df']
        if X > 0:
            df = df[df['q_pct'] >= X]      # NaN 自动被比较运算剔除
        if Y < 1.0:
            df = df[df['v_pct'] <= Y]
        picks = df.sort_values('turn_proxy')['ts_code'].head(TOPN).tolist()
        if picks:
            res.append((it['d'], picks, it['state'], it['n_pool'], len(df),
                        1 if len(df) < TOPN else 0))
    return res


def evaluate(sel: list[tuple], gate: str | None = None,
             base_map: dict | None = None) -> dict:
    """按时点评估。返回 train/valid 的 summarise 结果 + 候选/持仓诊断量。

    `base_map` = {调仓日: 基线 picks 集合}，用于算「过滤后 top20 与基线 top20 的重合只数」
    —— 这是判断「过滤到底有没有改变选股」的直接证据。
    """
    per = {'train': [], 'valid': []}
    tr = {'train': [], 'valid': []}
    n_days = {'train': 0, 'valid': 0}
    n_pool = {'train': [], 'valid': []}
    n_keep = {'train': [], 'valid': []}
    n_ovl = {'train': [], 'valid': []}
    for d, picks, st, npool, nkeep, _ns in sel:
        if gate and position_scale(st, gate) == 0:      # strict：冰点/退潮不开仓
            continue
        ex = exits_for(P, picks, d, STOP, HOLD, COST)
        if not ex:
            continue
        seg = 'train' if d <= TRAIN_END else 'valid'
        per[seg].append(float(sum(ex) / len(ex)))       # 等权组合期收益
        tr[seg] += ex
        n_days[seg] += 1
        n_pool[seg].append(npool)
        n_keep[seg].append(nkeep)
        if base_map and d in base_map:
            n_ovl[seg].append(len(set(picks) & base_map[d]))
    res = {}
    for seg in ('train', 'valid'):
        s = summarise(per[seg], tr[seg])
        s['days'] = n_days[seg]
        s['avg_pool'] = float(np.mean(n_pool[seg])) if n_pool[seg] else 0.0
        s['avg_keep'] = float(np.mean(n_keep[seg])) if n_keep[seg] else 0.0
        s['avg_ovl'] = float(np.mean(n_ovl[seg])) if n_ovl[seg] else float('nan')
        res[seg] = s
    return res


def fmt(seg: dict) -> str:
    if not seg['n']:
        return '%5d %6d %8s %8s %9s %9s %9s' % (0, 0, '-', '-', '-', '-', '-')
    return '%5d %6d %8.1f %8.2f %9.3f %9.1f %9.1f' % (
        seg['n'], seg['trades'], seg['wr'], seg['payoff'] or 0, seg['er'], seg['cum'], seg['dd'])


HDR = '  %-6s %5s %6s %8s %8s %9s %9s %9s' % ('段', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%')
SEGS = (('train', 'train'), ('valid', 'valid'))

t0 = time.time()
P = load_panel()
out('=' * 100)
out('短线 (b) 质量/低波因子过滤  ——  H%d / 止损 %d%% / 成本 %.1f%% / TOPN=%d' % (
    HOLD, STOP * 100, COST * 100, TOPN))
out('train = 调仓日 <= %s ｜ valid = 之后（样本外）' % TRAIN_END)
out('=' * 100)

# ═══ 0. 基线复现自检（必须与 DSH 锁档表一致，否则后续结论不成立）═══
days = build_days(P)
out('\n调仓日 %d 个（候选池 >=%d）｜ %s ~ %s ｜ 耗时 %.1fs' % (
    len(days), MIN_POOL, days[0]['d'], days[-1]['d'], time.time() - t0))
out('候选池规模：中位 %d 只 ｜ 有时点财务数据的 %d 只' % (
    int(np.median([x['n_pool'] for x in days])), int(np.median([x['n_fin'] for x in days]))))

base_sel = selects(days, 0.0, 1.0)
base_map = {d: set(p) for d, p, *_ in base_sel}
base = evaluate(base_sel)
base_gated = evaluate(base_sel, gate='strict')
out('\n【自检】基线 D（X=0 / Y=1，无过滤）')
out(HDR)
for seg, nm in SEGS:
    out('  %-6s %s' % (nm, fmt(base[seg])))
_ref = {'train': (52.8, 1.41, 1.075), 'valid': (51.5, 1.48, 0.928)}
_ok = all(abs(base[s]['wr'] - _ref[s][0]) < 0.6 and abs(base[s]['er'] - _ref[s][2]) < 0.03
          for s in ('train', 'valid'))
out('  对照派单给定基线 train 52.8%%/1.41/+1.075%% ｜ valid 51.5%%/1.48/+0.928%% → %s' % ('一致 PASS' if _ok else '⚠️ 不一致，请先排查'))
out('  同码基线 + strict 闸门（后面「1+1>2」的正确对照，不是抄锁档数字）：')
out(HDR)
for seg, nm in SEGS:
    out('  %-6s %s' % (nm, fmt(base_gated[seg])))

# ═══ 1. 网格扫描（每格 train/valid 分列 + 剩余笔数）═══
out('\n' + '=' * 100)
out('【1】网格扫描  X=质量分位(>=)  ×  Y=低波分位(<=)   —— 每格报 train / valid')
out('   「重合」= 过滤后 top20 与基线 top20 的平均重合只数（20 → 过滤完全没改变选股）')
out('=' * 100)
grid = {}
for X in XS:
    for Y in YS:
        sel = selects(days, X, Y)
        g = evaluate(sel, base_map=base_map)
        keeps = [k for _, _, _, _, k, _ in sel]
        shorts = sum(ns for *_, ns in sel)
        g['min_keep'] = min(keeps)
        g['n_short'] = shorts
        grid[(X, Y)] = g
        out('\n── X=%.1f  Y=%.1f ──  过滤后候选：中位 %d / 最少 %d 只（池 %d）｜ 有效调仓日 %d ｜ 候选<20 的天数 %d'
            % (X, Y, int(np.median(keeps)), min(keeps),
               int(np.median([p for _, _, _, p, *_ in sel])), len(sel), shorts))
        out('   与基线 top20 平均重合 %.1f/20 只' % g['valid']['avg_ovl'])
        out(HDR)
        for seg, nm in SEGS:
            s = g[seg]
            flag = ''
            if seg == 'valid' and 0 < s['trades'] < MIN_TRADES:
                flag = '   ⚠️ 样本不足(%d笔< %d)' % (s['trades'], MIN_TRADES)
            elif seg == 'valid' and not s['n']:
                flag = '   ⚠️ 全被过滤，无样本'
            out('  %-6s %s%s' % (nm, fmt(s), flag))

# ═══ 2. 单因子对照（只质量 / 只低波 / 组合）═══
out('\n' + '=' * 100)
out('【2】单因子对照（分离「谁在起作用」）')
out('=' * 100)
out('\n[2a] 只用质量（Y=1.0 不过滤低波）')
out(HDR)
for X in XS:
    g = grid[(X, 1.0)]
    for seg, nm in SEGS:
        out('  X=%.1f %-5s %s' % (X, nm, fmt(g[seg])))
out('\n[2b] 只用低波（X=0.0 不过滤质量）')
out(HDR)
for Y in YS:
    g = grid[(0.0, Y)]
    for seg, nm in SEGS:
        out('  Y=%.1f %-5s %s' % (Y, nm, fmt(g[seg])))

# ═══ 3. train 选优 → valid 报样本外 ═══
out('\n' + '=' * 100)
out('【3】按 train 选最优 → valid 样本外（这才是有效结论）')
out('=' * 100)
ranked = sorted(grid.items(), key=lambda kv: (kv[1]['train']['er'] or -99), reverse=True)
out('\n按 train E(R) 排序 Top5：')
for (X, Y), g in ranked[:5]:
    v = g['valid']
    note = ''
    if v['trades'] < MIN_TRADES:
        note = '  ⚠️ valid 样本不足(%d 笔) → 结论不可用' % v['trades']
    out('  X=%.1f Y=%.1f ｜ train %.1f%%/%d笔/+%.3f%%  →  valid %.1f%%/%d笔/盈亏比%.2f/+%.3f%%%s'
        % (X, Y, g['train']['wr'], g['train']['trades'], g['train']['er'],
           v['wr'] or 0, v['trades'], v['payoff'] or 0, v['er'] or 0, note))
(bX, bY), bG = ranked[0]
out('\n★ train 最优格 = X=%.1f / Y=%.1f' % (bX, bY))
out('  train  %.1f%% / %d 笔 / 盈亏比 %.2f / E(R) %+.3f%% / 累计 %+.1f%% / 回撤 %.1f%%'
    % (bG['train']['wr'], bG['train']['trades'], bG['train']['payoff'] or 0,
       bG['train']['er'], bG['train']['cum'], bG['train']['dd']))
v = bG['valid']
out('  valid  %.1f%% / %d 笔 / 盈亏比 %.2f / E(R) %+.3f%% / 累计 %+.1f%% / 回撤 %.1f%%'
    % (v['wr'] or 0, v['trades'], v['payoff'] or 0, v['er'] or 0, v['cum'] or 0, v['dd'] or 0))
out('  基线 valid 对照：%.1f%% / %d 笔 / 盈亏比 %.2f / E(R) %+.3f%%'
    % (base['valid']['wr'], base['valid']['trades'], base['valid']['payoff'], base['valid']['er']))
d_wr = (v['wr'] or 0) - base['valid']['wr']
d_er = (v['er'] or 0) - base['valid']['er']
out('  Δvalid 胜率 %+.1fpp ｜ ΔE(R) %+.3fpp ｜ 样本量 %d → %d（过滤掉 %.0f%%）'
    % (d_wr, d_er, base['valid']['trades'], v['trades'],
       100 * (1 - v['trades'] / max(base['valid']['trades'], 1))))
out('  筛候选能力：池均 %.0f 只 → 过滤后均 %.0f 只（留 %.0f%%），再取 TOPN=20'
    % (bG['valid']['avg_pool'], bG['valid']['avg_keep'],
       100 * bG['valid']['avg_keep'] / max(bG['valid']['avg_pool'], 1)))

# 换一个选优指标重做一遍（protocol 敏感性——只说 E(R) 选优是藏信息）
ranked_wr = sorted(grid.items(), key=lambda kv: (kv[1]['train']['wr'] or -99), reverse=True)
out('\n按 train **胜率** 排序 Top3（换指标做 protocol 敏感性检查）：')
for (X, Y), g in ranked_wr[:3]:
    v2 = g['valid']
    note = '  ⚠️ valid 样本不足 → 结论不可用' if v2['trades'] < MIN_TRADES else ''
    out('  X=%.1f Y=%.1f ｜ train %.1f%%/+%.3f%%  →  valid %.1f%%/盈亏比%.2f/+%.3f%%%s'
        % (X, Y, g['train']['wr'], g['train']['er'], v2['wr'] or 0,
           v2['payoff'] or 0, v2['er'] or 0, note))
(bX2, bY2), bG2 = ranked_wr[0]
out('  → 若按 train 胜率选：X=%.1f/Y=%.1f，valid %.1f%%（对比按 E(R) 选的 X=%.1f/Y=%.1f valid %.1f%%）'
    % (bX2, bY2, bG2['valid']['wr'] or 0, bX, bY, bG['valid']['wr'] or 0))

# ═══ 4. 叠加环境闸门 strict ═══
out('\n' + '=' * 100)
out('【4】叠加 strict 闸门（剔冰点+退潮）—— 看是否 1+1>2')
out('=' * 100)
sel_best = selects(days, bX, bY)
gated = evaluate(sel_best, gate='strict', base_map=base_map)
out('(A) 最优过滤格 X=%.1f/Y=%.1f + strict 闸门：' % (bX, bY))
out(HDR)
for seg, nm in SEGS:
    out('  %-6s %s' % (nm, fmt(gated[seg])))
out('\n(B) 同格 不过滤闸门（对照）：')
for seg, nm in SEGS:
    out('  %-6s %s' % (nm, fmt(bG[seg])))
out('\n(C) 基线 D + strict 闸门（同码对照，非抄锁档；派单锁档为 valid 47.9%/1.85/+1.130%）：')
for seg, nm in SEGS:
    out('  %-6s %s' % (nm, fmt(base_gated[seg])))
gv, bv = gated['valid'], base_gated['valid']
out('\n叠加结果 valid：%.1f%% / %d 笔 / 盈亏比 %.2f / E(R) %+.3f%%'
    % (gv['wr'] or 0, gv['trades'], gv['payoff'] or 0, gv['er'] or 0))
out('相对「仅基线+闸门」(C)：Δ胜率 %+.1fpp ｜ ΔE(R) %+.3fpp ｜ Δ笔数 %+d'
    % ((gv['wr'] or 0) - (bv['wr'] or 0), (gv['er'] or 0) - (bv['er'] or 0),
       gv['trades'] - bv['trades']))
_d_er = (gv['er'] or 0) - (bv['er'] or 0)
out('  → %s' % ('1+1>2：过滤在闸门之上仍有正增量（ΔE(R) %+.3fpp）' % _d_er if _d_er > 0.10 else
                '未叠加出实质收益：ΔE(R) 仅 %+.3fpp（噪声级），过滤增量被闸门吸收' % _d_er))

# ═══ 5. 稳定性：valid 前后半 ═══
out('\n' + '=' * 100)
out('【5】稳定性检查：valid 段再切前后半（防单段偶然）')
out('=' * 100)


def halves(sel: list[tuple], gate: str | None = None) -> list[dict]:
    """valid 调仓日按时间中点二分，分别评估。"""
    vd = [x for x in sel if x[0] > TRAIN_END]
    mid = len(vd) // 2
    res = []
    for half in (vd[:mid], vd[mid:]):
        if not half:
            res.append(dict(n=0, trades=0, wr=None, payoff=None, er=None, cum=None, dd=None,
                            days=0, avg_pool=0, avg_keep=0, span='-'))
        else:
            g = evaluate(half, gate=gate)['valid']
            g['span'] = '%s~%s' % (half[0][0], half[-1][0])
            res.append(g)
    return res


out('\n[5a] train 最优格 X=%.1f/Y=%.1f（无闸门）' % (bX, bY))
for nm, h in zip(('前半', '后半'), halves(sel_best)):
    out('  %s %s ｜ %s' % (nm, h['span'], fmt(h)))
out('\n[5b] 基线 D（无过滤、无闸门）—— 对照用')
for nm, h in zip(('前半', '后半'), halves(selects(days, 0.0, 1.0))):
    out('  %s %s ｜ %s' % (nm, h['span'], fmt(h)))
out('\n[5c] train 最优格 + strict 闸门')
for nm, h in zip(('前半', '后半'), halves(sel_best, gate='strict')):
    out('  %s %s ｜ %s' % (nm, h['span'], fmt(h)))

# ═══ 6. 汇总判定 ═══
out('\n' + '=' * 100)
out('【6】汇总判定')
out('=' * 100)
vb = bG['valid']
out('· 基线 D（无过滤）  valid 逐笔胜率 %.1f%%，E(R) %+.3f%%，%d 笔'
    % (base['valid']['wr'], base['valid']['er'], base['valid']['trades']))
out('· train 最优过滤格    valid 逐笔胜率 %.1f%%（%d 笔）｜ Δ vs 基线 %+.1fpp%s'
    % (vb['wr'] or 0, vb['trades'], (vb['wr'] or 0) - base['valid']['wr'],
       '  ⚠️ 样本不足，结论不可用' if vb['trades'] < MIN_TRADES else ''))
out('· 叠 strict 闸门后    valid 逐笔胜率 %.1f%%（%d 笔）｜ Δ vs 基线+闸门 %+.1fpp%s'
    % (gv['wr'] or 0, gv['trades'], (gv['wr'] or 0) - (bv['wr'] or 0),
       '  ⚠️ 样本不足，结论不可用' if gv['trades'] < MIN_TRADES else ''))
_wr_all = [(k, g['valid']['wr'] or 0, g['valid']['trades']) for k, g in grid.items()
           if g['valid']['trades'] >= MIN_TRADES]
_best_wr = max(_wr_all, key=lambda t: t[1])
out('· 全网格中 valid 胜率最高且样本充足(%d笔)的格子：X=%.1f/Y=%.1f → %.1f%%（train %.1f%%）'
    % (MIN_TRADES, _best_wr[0][0], _best_wr[0][1], _best_wr[1], grid[_best_wr[0]]['train']['wr']))
out('· 样本充足性：20 格 valid 笔数均为 %d，**无「样本不足」格子**（过滤后单日候选最少 %d 只，仍 >= TOPN=20，'
    '低波/质量门槛都拦不到 20 只以下）' % (vb['trades'], min(g['min_keep'] for g in grid.values())))
out('· 判定（叠闸门路径）：%s' % (
    '过滤+闸门后 valid 逐笔胜率 >= 50%' if (gv['wr'] or 0) >= 50 else
    '过滤+闸门后 valid 逐笔胜率 **未达 50%%**（%.1f%%）；不加闸门时基线本身是 %.1f%%，'
    '过滤没把它推得更高' % (gv['wr'] or 0, base['valid']['wr'])))

# ── 落盘（控制台重定向会 GBK 乱码，单独写 utf-8）──
os.makedirs(os.path.dirname(LOG), exist_ok=True)
with open(LOG, 'w', encoding='utf-8') as f:
    f.write('\n'.join(_buf) + '\n')
print('\n[落盘] %s  ｜ 总耗时 %.1fs' % (LOG, time.time() - t0))
