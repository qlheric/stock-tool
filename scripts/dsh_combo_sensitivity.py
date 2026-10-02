"""DSH 亲验 v11：三件套参数敏感性（防"悬崖最优"）

对 DGS 组合（低量能 + 环境闸门 strict + 固定止损）扫三组参数，**训练段/验证段分别给**：
  网格 A：方向过滤分位上限 pct_cap ∈ {0.60, 0.70, 0.80, 0.90, 1.00}（止损 −5%、持有 5）
  网格 B：固定止损 ∈ {−2%, −3%, −5%, −8%, −10%, 不止损} × 持有期 ∈ {3, 5, 10}（cap=0.80）
判据：①验证段是否与训练段同向 ②选定档（cap=0.80 / 止损−5% / 持有5）附近是否平滑（无悬崖）
"""
import argparse, sqlite3, sys, time
import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
sys.stdout.reconfigure(encoding='utf-8')
from app.services.regime_service import DailyMarketStat, rolling_regime_series, position_scale
from app.services.direction_filter import apply_direction_filter, DirectionFilterConfig
from app.services.exit_rules import exit_return, summarize_exits
import cost_model

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
TRAIN_END = '2025-06-30'
# ── 成本口径（派单 20261002-2105）：默认 real（真实档，含最低佣金 5 元）；
#    --cost-model=legacy 回旧口径（固定双向 0.2%）。单一实现见 scripts/cost_model.py ──
_ap = argparse.ArgumentParser(description='三件套参数敏感性（成本口径可选）')
_ap.add_argument('--cost-model', choices=['legacy', 'real'], default='real')
_ap.add_argument('--capital', type=float, default=100000.0)
_ap.add_argument('--topn', type=int, default=20)
_ap.add_argument('--rebal', type=int, default=5)
_ARGS = _ap.parse_args()
CAPITAL, TOPN, REBAL = _ARGS.capital, _ARGS.topn, _ARGS.rebal
COST = cost_model.cost_for_model(_ARGS.cost_model, CAPITAL, TOPN)
print('成本口径 %s ｜ 单笔往返 %.3f%% ｜ capital=%.0f topn=%d rebal=%d' % (
    _ARGS.cost_model, 100 * COST, CAPITAL, TOPN, REBAL))
t0 = time.time()

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])
k = pd.read_sql_query("select ts_code,trade_date,open,high,low,close,pct_chg,vol from kline_daily where trade_date>=? order by ts_code,trade_date",
                      con, params=(START,))
k = k[k['ts_code'].isin(keep)].reset_index(drop=True)
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()
k['lim'] = k['ts_code'].map(lambda ts: 19.5 if str(ts).startswith(('300', '301', '688')) else 9.8)

code_a, td_a, open_a, high_a, low_a, close_a = (k['ts_code'].to_numpy(), k['trade_date'].to_numpy(),
                                               k['open'].to_numpy(), k['high'].to_numpy(),
                                               k['low'].to_numpy(), k['close'].to_numpy())
daily = {}
for i in range(len(k)):
    e = daily.setdefault(td_a[i], [0, 0, 0])
    if k['pct_chg'].iat[i] >= k['lim'].iat[i]: e[0] += 1
    if k['r'].iat[i] > 0: e[1] += 1
    elif k['r'].iat[i] < 0: e[2] += 1
stats = [DailyMarketStat(trade_date=d, limit_up=v[0], adv=v[1], dec=v[2]) for d, v in sorted(daily.items())]
regime = pd.DataFrame(rolling_regime_series(stats, window=250, min_periods=60))
state_of = dict(zip(regime['trade_date'], regime['state']))
pos = {(code_a[i], td_a[i]): i for i in range(len(k))}

dates = sorted(set(td_a))
rebal = dates[60::REBAL]
# 预算：每个调仓日的候选池 + 状态（与参数无关，先缓存）
cache = []
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200: continue
    cache.append((d, snap['ts_code'].tolist(), dict(zip(snap['ts_code'], snap['turn_proxy'])),
                  state_of.get(d)))
print('预缓存 %.1fs ｜ 调仓日 %d' % (time.time() - t0, len(cache)))

def picks_for(codes, turn_map, cap):
    res = apply_direction_filter([{"ts_code": c, "score": 0.0} for c in codes], turn_map,
                                 DirectionFilterConfig(pct_cap=cap, soft_weight=1.0))
    return [r['ts_code'] for r in sorted(res['kept'], key=lambda r: r['score_adj'], reverse=True)[:TOPN]]

def exits_for(picks, d, stop, hold):
    out = []
    for c in picks:
        i0 = pos.get((c, d))
        if i0 is None: continue
        nxt = [i for i in range(i0 + 1, min(i0 + 1 + hold, len(k))) if code_a[i] == c]
        if not nxt: continue
        sp = stop if stop is not None else -0.99
        out.append(exit_return(close_a[i0], open_a[nxt], high_a[nxt], low_a[nxt], close_a[nxt],
                               stop_pct=sp, hold=hold, cost=COST).exit_ret)
    return out

def evaluate(cap, stop, hold):
    per = {'train': [], 'valid': []}
    trades = {'train': [], 'valid': []}
    for d, codes, turn_map, st in cache:
        if position_scale(st, 'strict') == 0:      # 闸门：冰点/退潮不出手
            continue
        picks = picks_for(codes, turn_map, cap)
        ex = exits_for(picks, d, stop, hold)
        if not ex: continue
        seg = 'train' if d <= TRAIN_END else 'valid'
        per[seg].append(float(np.mean(ex)))
        trades[seg] += ex
    out = {}
    for seg in ('train', 'valid'):
        v = per[seg]
        if not v:
            out[seg] = None; continue
        nav = np.cumprod([1 + x for x in v])
        m = summarize_exits(trades[seg])
        out[seg] = dict(n=len(v), er=100 * np.mean(v), cum=100 * (nav[-1] - 1),
                        dd=100 * float((nav / np.maximum.accumulate(nav) - 1).min()),
                        wr=m['win_rate'], po=m['payoff'])
    return out

print('\n=== 网格 A：方向过滤分位上限 pct_cap（止损 −5%、持有 5）===')
print('%-8s | %-46s | %-46s' % ('cap', 'train（期数/E(R)净/逐笔胜率/盈亏比/回撤）', 'valid（同上）'))
for cap in (0.60, 0.70, 0.80, 0.90, 1.00):
    r = evaluate(cap, -0.05, 5)
    def fmt(x):
        return '—' if not x else '%3d | %+6.3f%% | %5.1f%% | %.2f | %6.1f%%' % (
            x['n'], x['er'], x['wr'] or 0, x['po'] or 0, x['dd'])
    print('%-8.2f | %-46s | %-46s' % (cap, fmt(r['train']), fmt(r['valid'])))

print('\n=== 网格 B：固定止损 × 持有期（cap=0.80）—— 含逐笔胜率（达标三条件之一）===')
for hold in (3, 5, 10):
    print('-- 持有 %d 日 --' % hold)
    print('  %-9s | %-46s | %-46s' % ('止损', 'train（期数/E(R)净/胜率/盈亏比/回撤）', 'valid（同上）'))
    for stop in (-0.02, -0.03, -0.05, -0.08, -0.10, None):
        r = evaluate(0.80, stop, hold)
        def fmt2(x):
            return '—' if not x else '%3d | %+6.3f%% | %5.1f%% | %.2f | %6.1f%%' % (
                x['n'], x['er'], x['wr'] or 0, x['po'] or 0, x['dd'])
        print('  %-9s | %-46s | %-46s' % (
            ('不止损' if stop is None else '%+.0f%%' % (stop * 100)), fmt2(r['train']), fmt2(r['valid'])))
print('\n总耗时 %.1fs' % (time.time() - t0))
