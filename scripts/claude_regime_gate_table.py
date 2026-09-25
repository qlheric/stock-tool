# -*- coding: utf-8 -*-
"""环境四态闸门判定表（线 × 四态 × train/valid）—— P0 派单证据计算子任务。

口径与 scripts/claude_shortline_baseline_check.py **逐条对齐**（不得自创）：
  - 池子/选股：每个调仓日 `k[(trade_date==d) & (hist_days>=120)][['ts_code','turn_proxy']].dropna()`，
    候选池 <200 只的调仓日丢弃；按 turn_proxy 升序取前 TOPN=20（低量能方向 D 组合）。
  - 三线锁档：直接 import three_piece_config（HOLD_DAYS / STOP_PCT），不抄数。
  - 成本：exits_for 默认 COST=0.002 已含，不重复扣。
  - 分段：TRAIN_END='2025-06-30'（d <= TRAIN_END → train，否则 valid）。
  - 反前视：四态用面板里已有的滚动分位 state_of，**不用**全样本分位重算（B 段仅作对照）。

产出：
  1) lowturn 判定表（主表）+ highturn 对照表（方向符号对照，**代理口径**，不等价 DSH 原策略回测）
  2) 各线的闸门 strict / ice_only 汇总（用于自证或推翻「只剔冰点反而更差」这句）
  3) 反前视自检：全样本分位 vs 滚动分位的判定翻转日数（绝对数/百分比）
  4) selftest()：分栏期数之和 == 独立统计期数；summarise 空输入不炸

跑法（仅此解释器）：
  cd /g/workagent1/stock-tool && backend/.venv/Scripts/python.exe scripts/claude_regime_gate_table.py > logs/claude_regime_gate_table.txt 2>&1
"""
from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding='utf-8')   # Windows 控制台默认 GBK，不重设会 UnicodeEncodeError
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
sys.path.insert(0, r'G:\workagent1\stock-tool\backend')

from claude_shortline_core import load_panel, exits_for, summarise, TOPN   # noqa: E402
from app.services.three_piece_config import HOLD_DAYS, STOP_PCT           # noqa: E402
from app.services.regime_service import (                                 # noqa: E402
    DailyMarketStat, full_sample_regime_series, position_scale,
    STATE_ICE, STATE_EBB, STATE_RECOVER, STATE_CLIMAX,
)

TRAIN_END = '2025-06-30'
STATES = (STATE_ICE, STATE_EBB, STATE_RECOVER, STATE_CLIMAX)   # 冰点/退潮/复苏/高潮
LINES = ('short', 'mid', 'long')
MIN_N = 8                     # 期数低于此值 → 标注「样本不足」
COLS = ('线', '态', '段', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%')
FMT = '  %-6s %-4s %-6s %5s %6s %8s %8s %9s %9s %9s'
FMT_HEAD = '  %-6s %-4s %-6s %5s %6s %8s %8s %9s %9s %9s' % COLS

P = load_panel()
K = P['k']
EXITS: dict = {}              # (线, 调仓日) → 逐笔收益；同一格被 7 次评估复用，避免重复算


def picks_cache(direction: str = 'low') -> list:
    """每个调仓日的候选票（与参数无关，先缓存）。

    direction='low' → turn_proxy **升序**前 TOPN（低量能方向，D 组合，与基线一致）
    direction='high'→ turn_proxy **降序**前 TOPN（追涨/高量能代理，A 段对照）
    """
    out = []
    for d in P['rebal']:
        snap = K[(K['trade_date'] == d) & (K['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
        if len(snap) < 200:
            continue
        s = snap.sort_values('turn_proxy', ascending=(direction == 'low'))
        out.append((d, s['ts_code'].head(TOPN).tolist(), P['state_of'].get(d)))
    return out


def ev(cache: list, line: str, keep=None) -> dict:
    """按 keep(状态)->bool 过滤调仓日，返回 {段: (汇总, 期列表)}。

    keep=None → 全时段（无闸门）。keep 只按**日期状态**过滤，与 position_scale 的
    「None 保守放行」语义一致（state=None 的日期在闸门口径下必须保留）。
    """
    hold, stop = HOLD_DAYS[line], STOP_PCT[line]
    per = {'train': [], 'valid': []}
    tr = {'train': [], 'valid': []}
    ds = {'train': [], 'valid': []}
    for d, picks, st in cache:
        if keep is not None and not keep(st):
            continue
        key = (line, d, tuple(picks))     # 必须含 picks：lowturn/highturn 同一调仓日票不同
        if key not in EXITS:
            EXITS[key] = exits_for(P, picks, d, stop, hold)
        ex = EXITS[key]
        if not ex:
            continue
        seg = 'train' if d <= TRAIN_END else 'valid'
        per[seg].append(float(sum(ex) / len(ex)))
        tr[seg] += ex
        ds[seg].append((d, st))
    return {seg: (summarise(per[seg], tr[seg]), ds[seg]) for seg in ('train', 'valid')}


def print_table(title: str, cache: list, note: str = '') -> dict:
    """打印 线 × (四态 + 全时段) × 段 的判定表；返回原始数值供 selftest 用。"""
    print('\n' + '=' * 100)
    print('=== %s ===' % title)
    if note:
        print('    %s' % note)
    print('=' * 100)
    print(FMT_HEAD)
    raw = {}
    for line in LINES:
        print('  ' + '-' * 96)
        for label, keep in _buckets():
            res = ev(cache, line, keep)
            raw[(line, label)] = res
            for seg in ('train', 'valid'):
                r, ds = res[seg]
                raw[(line, label, seg, 'n_dates')] = len(ds)
                print(_row(line, label, seg, r))
    return raw


def _state_buckets():
    """四态 + 未判定（None 日期）—— 对调仓日构成**划分**（互斥且完备）。"""
    for s in STATES:
        yield s, (lambda st, s=s: st == s)
    yield '未判定', (lambda st: st is None)


def _buckets():
    """打印用：(四态 + 未判定) + 全时段基准行。"""
    yield from _state_buckets()
    yield '全时段', None


def _row(line: str, label: str, seg: str, r: dict) -> str:
    if not r['n']:
        return FMT % (line, label, seg, 0, 0, '-', '-', '-', '-', '-')
    flag = '  ⚠️样本不足' if r['n'] < MIN_N else ''
    return (FMT % (line, label, seg, r['n'], r['trades'], '%.1f' % r['wr'], '%.2f' % r['payoff'],
                   '%+.3f' % r['er'], '%+.1f' % r['cum'], '%.1f' % r['dd'])) + flag


def print_gates(cache: list, title: str) -> None:
    """闸门口径汇总（strict=剔冰点+退潮 / ice_only=只剔冰点），与基线脚本的 position_scale 口径一致。"""
    print('\n' + '=' * 100)
    print('=== %s：闸门口径汇总（strict / ice_only / 全时段）===' % title)
    print('=' * 100)
    print(FMT_HEAD)
    modes = [
        ('strict', lambda st: position_scale(st, 'strict') > 0),
        ('ice_only', lambda st: position_scale(st, 'ice_only') > 0),
        # 反事实对照：只剔退潮（保留冰点）—— 用于区分「退潮是拖累」与「冰点是收益源」
        ('ebb_only', lambda st: st != STATE_EBB),
        ('off', None),
    ]
    for line in LINES:
        print('  ' + '-' * 96)
        for label, keep in modes:
            res = ev(cache, line, keep)
            for seg in ('train', 'valid'):
                r = res[seg][0]
                print(_row(line, label, seg, r))


def anti_lookahead(P: dict) -> dict:
    """反前视自检：全样本分位判定 vs 滚动分位判定的逐日翻转统计。"""
    stats = [DailyMarketStat(trade_date=r.trade_date, limit_up=int(r.limit_up),
                             adv=int(r.adv), dec=int(r.dec))
             for r in P['daily'].itertuples()]
    rebal = set(P['rebal'])
    roll = {x['trade_date']: x['state'] for x in P['regime']}
    full = {x['trade_date']: x['state'] for x in full_sample_regime_series(stats)}
    days = sorted(roll)
    # 口径：rolling 判 None 的日子（样本不足）不计入翻转分母，单列
    judged = [d for d in days if roll[d] is not None]
    flips = [d for d in judged if roll[d] != full[d]]
    rj = [d for d in judged if d in rebal]
    rf = [d for d in rj if roll[d] != full[d]]
    return dict(days=len(days), none=len(days) - len(judged), judged=len(judged),
                flips=len(flips), rebal=len(rj), rebal_flips=len(rf),
                examples=[(d, roll[d], full[d]) for d in flips[:10]])


def selftest(cache: list) -> None:
    """硬性自检：分栏期数之和 == 独立统计期数；summarise 空输入不炸。"""
    # 1) 四态 + 未判定 是调仓日的一个**划分**，其期数之和必须等于全时段（独立统计）
    for line in LINES:
        for seg in ('train', 'valid'):
            tot, total_ds = ev(cache, line, None)[seg]        # 全时段（无闸门）独立统计
            assert ev(cache, line, None)[seg][0]['n'] == tot['n'], '全时段两次统计不一致'
            ssum, seen = 0, set()
            for label, keep in _state_buckets():
                r, ds = ev(cache, line, keep)[seg]
                ssum += len(ds)
                assert r['n'] == len(ds)
                assert (r['trades'] > 0) == (r['n'] > 0), '期数/笔数一致性破裂'
                for d, _st in ds:
                    assert d not in seen, '调仓日 %s 落在多个态（划分不成立）' % d
                    seen.add(d)
            # 分栏期数之和 == 全时段期数，且分栏覆盖的正是全时段那批调仓日
            assert ssum == tot['n'], '分栏期数之和 %d != 全时段期数 %d' % (ssum, tot['n'])
            assert seen == {d for d, _st in total_ds}, '分栏覆盖的调仓日集合与全时段不一致'
    # 2) summarise 空输入
    e = summarise([], [])
    assert e['n'] == 0 and e['trades'] == 0 and e['wr'] is None and e['cum'] is None
    # 3) 分区覆盖：所有进入样本的调仓日状态只可能是四态之一或 None
    for d, _p, st in cache:
        assert st in STATES or st is None, '未知状态 %r @ %s' % (st, d)
    # 4) 三线锁档来自 config，未被本脚本改写
    assert (HOLD_DAYS['short'], HOLD_DAYS['mid'], HOLD_DAYS['long']) == (3, 5, 10)
    assert (STOP_PCT['short'], STOP_PCT['mid'], STOP_PCT['long']) == (-0.10, -0.08, -0.05)
    print('\nSELFTEST OK')


def main() -> None:
    low = picks_cache('low')
    high = picks_cache('high')
    print('[表] 调仓日：lowturn %d 个 ｜ highturn %d 个（候选池 >=200 过滤后）' % (len(low), len(high)))
    n_none_low = sum(1 for _d, _p, st in low if st is None)

    raw_low = print_table(
        '主表 lowturn（turn_proxy 升序前 TOPN=20，低量能方向 D 组合）', low,
        '分段 train: d <= %s ｜ valid: d > %s ｜ 成本 0.2%% 已含 ｜ 四态=滚动分位（反前视）'
        % (TRAIN_END, TRAIN_END))
    raw_high = print_table(
        '对照表 highturn（turn_proxy 降序前 TOPN=20，追涨/高量能**代理**）', high,
        '⚠️ 代理口径：仅取票方向反向，**不等价**于 DSH 原策略回测，只用于验证闸门必须与方向成对')
    # 若两方向结果完全相同 → 取票方向没生效或缓存键串了（曾踩过：EXITS 键漏 picks）
    assert raw_low != raw_high, 'highturn 与 lowturn 结果完全一致，取票方向未生效'
    print_gates(low, 'lowturn')
    print_gates(high, 'highturn')

    # 反前视自检
    la = anti_lookahead(P)
    print('\n' + '=' * 100)
    print('=== 反前视自检：全样本分位 vs 滚动分位 的判定翻转 ===')
    print('=' * 100)
    print('  交易日总数            %d' % la['days'])
    print('  滚动版判 None（样本不足，不计入翻转分母） %d' % la['none'])
    print('  可比交易日            %d' % la['judged'])
    print('  判定翻转日数          %d（占可比 %d 日的 %.1f%%）'
          % (la['flips'], la['judged'], 100.0 * la['flips'] / max(la['judged'], 1)))
    print('  其中调仓日            %d / %d 个翻转（%.1f%%）'
          % (la['rebal_flips'], la['rebal'], 100.0 * la['rebal_flips'] / max(la['rebal'], 1)))
    print('  翻转样例（日, 滚动态, 全样本态）: %s' % la['examples'])
    print('  ⚠️ 若用全样本分位，判定会被未来信息改写 → 严禁用于实盘/闸门')

    # 拦截候选速查（valid 段 E(R) 排序）
    print('\n' + '=' * 100)
    print('=== 拦截候选速查（lowturn，valid 段按 E(R)%%/笔 升序；期数 < %d 标样本不足）===' % MIN_N)
    print('=' * 100)
    for line in LINES:
        rows = []
        for s in STATES:
            r, ds = raw_low[(line, s)]['valid']
            if r['n']:
                rows.append((r['er'], s, r['n'], r['wr'], r['payoff']))
        rows.sort()
        txt = ' ｜ '.join('%s %.3f%%(期%d/胜%.1f%%/比%.2f)%s'
                          % (s, er, n, wr, pf, '[样本不足]' if n < MIN_N else '')
                          for er, s, n, wr, pf in rows)
        print('  %-6s %s' % (line, txt))
    print('\n  注：n_none（未判定调仓日，lowturn）= %d；未判定日在闸门口径下保守放行。' % n_none_low)

    selftest(low)
    print('  ⚠️ 期数 < %d 的格一律标「样本不足，不足以支撑拦截决策」' % MIN_N)


if __name__ == '__main__':
    main()
