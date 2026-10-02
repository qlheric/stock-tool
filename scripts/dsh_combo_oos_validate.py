"""DSH 亲验 v10（性能版）：三件套组合的分段样本外验证

组合：环境闸门（regime_service strict）+ 方向过滤（direction_filter 低量能）+ 退出规则（exit_rules 固定止损）
分段：train 2024-06~2025-06 / valid 2025-07~2026-09（不拟合参数，属"分段稳健性检验"）
对照：B 现状追涨 / D 低量能 / DG D+闸门 / DGS DG+固定止损

性能：用 (ts_code, trade_date) → 行号 的预建映射，逐笔 O(1) 取后续 bar（上一版在循环里反复做全表
      np.where / DataFrame 过滤 → 10 分钟超时；本版应 <1 分钟）。
"""
import argparse, sqlite3, sys, time
import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
sys.stdout.reconfigure(encoding='utf-8')
from app.services.regime_service import DailyMarketStat, rolling_regime_series, position_scale
from app.services.direction_filter import apply_direction_filter, DirectionFilterConfig
from app.services.exit_rules import exit_return, LINE_STOP, summarize_exits
import cost_model

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
TRAIN_END = '2025-06-30'
# ── 成本口径（派单 20261002-2105）：默认 real（真实档，含最低佣金 5 元）；
#    --cost-model=legacy 回旧口径（固定双向 0.2%）便于对照。单一实现见 scripts/cost_model.py ──
_ap = argparse.ArgumentParser(description='三件套组合分段样本外验证（成本口径可选）')
_ap.add_argument('--cost-model', choices=['legacy', 'real'], default='real')
_ap.add_argument('--capital', type=float, default=100000.0, help='组合资金（元），真实成本入参')
_ap.add_argument('--topn', type=int, default=20)
_ap.add_argument('--rebal', type=int, default=5, help='调仓间隔（交易日）：周频 5 / 月频 21')
_ap.add_argument('--hold', type=int, default=5)
_ARGS = _ap.parse_args()
CAPITAL, TOPN, REBAL, HOLD = _ARGS.capital, _ARGS.topn, _ARGS.rebal, _ARGS.hold
COST = cost_model.cost_for_model(_ARGS.cost_model, CAPITAL, TOPN)
print('成本口径 %s ｜ 单笔往返 %.3f%% ｜ capital=%.0f topn=%d rebal=%d hold=%d' % (
    _ARGS.cost_model, 100 * COST, CAPITAL, TOPN, REBAL, HOLD))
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

# ── 环境四态（滚动，反前视）──
k['lim'] = k['ts_code'].map(lambda ts: 19.5 if str(ts).startswith(('300', '301', '688')) else 9.8)
lim_a = k['lim'].to_numpy()
r_a = k['r'].to_numpy()
td_a = k['trade_date'].to_numpy()
daily = {}
lu_vals, code_a0 = k['pct_chg'].to_numpy(), k['ts_code'].to_numpy()
for i in range(len(k)):
    d = td_a[i]
    e = daily.setdefault(d, [0, 0, 0])
    if code_a0[i] and lu_vals[i] >= lim_a[i]:
        e[0] += 1
    if r_a[i] > 0:
        e[1] += 1
    elif r_a[i] < 0:
        e[2] += 1
stats = [DailyMarketStat(trade_date=d, limit_up=v[0], adv=v[1], dec=v[2]) for d, v in sorted(daily.items())]
regime = pd.DataFrame(rolling_regime_series(stats, window=250, min_periods=60))
state_of = dict(zip(regime['trade_date'], regime['state']))

code_a, open_a, high_a, low_a, close_a, fwd5_a = (k['ts_code'].to_numpy(), k['open'].to_numpy(),
                                                 k['high'].to_numpy(), k['low'].to_numpy(),
                                                 k['close'].to_numpy(), k['fwd5'].to_numpy())
# (code, date) → 行号（O(1) 定位）
pos = {}
for i in range(len(k)):
    pos[(code_a[i], td_a[i])] = i
print('数据装载 %.1fs ｜ 行 %d ｜ (code,date) 索引 %d' % (time.time() - t0, len(k), len(pos)))

def exit_of(code, d):
    i0 = pos.get((code, d))
    if i0 is None:
        return None
    nxt = [i0 + j for j in range(1, HOLD + 1)]
    nxt = [i for i in nxt if i < len(k) and code_a[i] == code]
    if not nxt:
        return None
    return exit_return(close_a[i0], open_a[nxt], high_a[nxt], low_a[nxt], close_a[nxt],
                       stop_pct=LINE_STOP['mid'], hold=HOLD, cost=COST).exit_ret

dates = sorted(set(td_a))
rebal = dates[60::REBAL]
rows = []
t1 = time.time()
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200:
        continue
    codes = snap['ts_code'].tolist()
    turn_map = dict(zip(snap['ts_code'], snap['turn_proxy']))
    res = apply_direction_filter([{"ts_code": c, "score": 0.0} for c in codes], turn_map,
                                 DirectionFilterConfig(pct_cap=0.80, soft_weight=1.0))
    low_pick = [r['ts_code'] for r in sorted(res['kept'], key=lambda r: r['score_adj'], reverse=True)[:TOPN]]
    high_pick = [c for c in sorted(codes, key=lambda c: turn_map.get(c, 0.0), reverse=True)[:TOPN]]
    st = state_of.get(d)
    gate = position_scale(st, 'strict')
    rec = dict(date=d, seg=('train' if d <= TRAIN_END else 'valid'), state=st, gate=gate)
    for tag, picks in (('B', high_pick), ('D', low_pick)):
        base = [fwd5_a[pos[(c, d)]] - COST for c in picks
                if (c, d) in pos and not np.isnan(fwd5_a[pos[(c, d)]])]
        ex = [x for x in (exit_of(c, d) for c in picks) if x is not None]
        rec[tag + '_n'] = len(base)
        rec[tag + '_base'] = float(np.mean(base)) if base else None
        rec[tag + '_stop'] = float(np.mean(ex)) if ex else None
        rec[tag + '_trades'] = ex
    # 等权全市场基准（同日同票粒度、同持有期、不计成本）：snap 内全部票的 fwd5 均值
    bvals = [fwd5_a[pos[(c, d)]] for c in codes
             if (c, d) in pos and not np.isnan(fwd5_a[pos[(c, d)]])]
    rec['bench'] = float(np.mean(bvals)) if bvals else None
    rows.append(rec)

df = pd.DataFrame(rows)
PPY = 252.0 / REBAL          # 年化频次（周频 rebal=5 -> 50.4；月频 21 -> 12）
print('回测 %.1fs ｜ 期数 %d（train %d / valid %d）\n' % (
    time.time() - t1, len(df), (df['seg'] == 'train').sum(), (df['seg'] == 'valid').sum()))

def _sharpe(v, ppy):
    a = np.asarray(v, dtype=float)
    sd = a.std(ddof=1) if len(a) > 1 else 0.0
    return float(a.mean() / sd * np.sqrt(ppy)) if sd > 0 else 0.0

def agg(sub, col, gate=False, trades=None):
    s = sub if not gate else sub[sub['gate'] > 0]
    v = s[col].dropna().tolist()
    if not v:
        return None
    nav = np.cumprod([1 + x for x in v])
    out = dict(n=len(v), er=100 * np.mean(v), cum=100 * (nav[-1] - 1),
               dd=100 * float((nav / np.maximum.accumulate(nav) - 1).min()),
               sharpe=_sharpe(v, PPY))
    if trades is not None:
        allt = [x for lst in s[trades].dropna() for x in lst]
        if allt:
            m = summarize_exits(allt)
            out.update(win_rate=m['win_rate'], payoff=m['payoff'])
    return out

print('%-16s %-8s %5s %10s %10s %9s %7s %9s %8s' % (
    '组合', '分段', '期数', 'E(R)净%/期', '累计%', '回撤%', '夏普', '逐笔胜率%', '盈亏比'))
for seg in ('train', 'valid', '全样本'):
    sub = df if seg == '全样本' else df[df['seg'] == seg]
    for label, col, gate, tr in (('B 现状追涨', 'B_base', False, None),
                                 ('D 低量能', 'D_base', False, None),
                                 ('DG D+闸门', 'D_base', True, None),
                                 ('DGS D+闸门+止损', 'D_stop', True, 'D_trades')):
        a = agg(sub, col, gate, tr)
        if a:
            print('%-16s %-8s %5d %10.3f %10.1f %9.1f %7.2f %9s %8s' % (
                label, seg, a['n'], a['er'], a['cum'], a['dd'], a['sharpe'],
                ('%.1f' % a['win_rate']) if 'win_rate' in a else '—',
                ('%.2f' % a['payoff']) if a.get('payoff') else '—'))
    print()

print('环境分布（调仓日）：', df['state'].value_counts(dropna=False).to_dict())

# ── 机器可读汇总（供成本口径对照驱动解析；末行单行 JSON）──
import json
_sum = {'cost_model': _ARGS.cost_model, 'capital': CAPITAL, 'topn': TOPN, 'rebal': REBAL,
        'hold': HOLD, 'ppy': round(PPY, 4), 'segs': {}}
for seg in ('train', 'valid', '全样本'):
    sub = df if seg == '全样本' else df[df['seg'] == seg]
    bv = sub['bench'].dropna().tolist()
    d = {}
    if bv:
        bnav = np.cumprod([1 + x for x in bv])
        d['bench'] = {'n': len(bv), 'cum': round(100 * (bnav[-1] - 1), 4),
                      'dd': round(100 * float((bnav / np.maximum.accumulate(bnav) - 1).min()), 4),
                      'sharpe': round(_sharpe(bv, PPY), 4),
                      'er': round(100 * float(np.mean(bv)), 4)}
    for label, col, gate, tr in (('DGS', 'D_stop', True, 'D_trades'),
                                 ('DG', 'D_base', True, None),
                                 ('D', 'D_base', False, None),
                                 ('B', 'B_base', False, None)):
        a = agg(sub, col, gate, tr)
        if a:
            d[label] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in a.items()
                        if k != 'trades'}
    _sum['segs'][seg] = d
print('__JSON__' + json.dumps(_sum, ensure_ascii=False))
