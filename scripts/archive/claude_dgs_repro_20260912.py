"""实现侧复现 DGS 验证段数字（派单 20260911-2010 第 6 项 / 0155 §三-4）。

目标：用**项目真实代码路径**（regime_service / direction_filter / exit_rules / three_piece_config
四个生产模块，非另写简化模型）跑出 DGS（= D 低量能 + 环境闸门 strict + 固定止损）在
valid 段（2025-07-01~2026-09）的四个指标，与 DSH 基线逐项对照：

    基线： E(R)净/期 +1.187% ｜ 逐笔胜率 45.4% ｜ 盈亏比 1.91 ｜ 最大回撤 −11.7%

三个组合都跑，用于归因（口径差异定位）：
  A. DGS 基线口径  —— hold=5、stop=exit_rules.LINE_STOP['mid']=−0.05、闸门 strict
     （= DSH 脚本 dsh_combo_oos_validate.py 那一行的参数点；§三-4 的复现靶）
  B. 生产锁档口径  —— hold=three_piece_config.HOLD_DAYS['mid']=5、
     stop=three_piece_config.STOP_PCT['mid']=−0.08、闸门 strict
     （= 我接入后**实际发给生产**的波段档；与 A 差在止损档位）
  C. A 的参数 + 当前生效闸门档案 —— three_piece_config.GATE_PROFILE='momentum'
     （stopped_states=('高潮',)）→ 量化 2026-09-11 16:00 P0 单授权的 strict→momentum 切换影响

口径（全部对齐基线脚本，逐行可核）：
  - 数据源：生产库只读 `mode=ro`；kline_daily ≥2024-06-01；剔除 ST / .BJ（stock_basic is_active=1）
  - 股票池：全部 A 股（非行业中性化）；每期横截面 hist_days>=120
  - 调仓：周频 REBAL=5（dates[60::5]）；每期 TOPN=20 等权
  - 选股：低量能方向 = apply_direction_filter(pct_cap=CFG.DIR_FILTER_PCT, soft_weight=1.0)
          按 score_adj 降序取前 20
  - 成本：COST=0.002（双向，在 exit_return / 基线收益里扣）
  - 环境态：rolling_regime_series(window=250, min_periods=60)，**滚动分位，反前视**
  - 分段：train ≤2025-06-30 / valid >2025-06-30
  - 回撤：按期收益累乘净值 nav 的 max drawdown

⚠️ 与 exit_rules 文档要求的差异（复现靶是基线口径，故**故意不改**，见报告「局限」）：
  exit_return 未传 adj_factors / entry_adj_factor（= 未复权），与 DSH 基线脚本一致；
  exit_rules docstring 要求生产必须传后复权因子。
"""
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.stdout.reconfigure(encoding='utf-8')

import app.services.three_piece_config as CFG  # 生产单点配置（实现侧口径来源）
from app.services.direction_filter import DirectionFilterConfig, apply_direction_filter
from app.services.exit_rules import LINE_STOP, exit_return, summarize_exits
from app.services.regime_service import DailyMarketStat, position_scale, rolling_regime_series

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
REBAL, TOPN, COST = 5, 20, 0.002
TRAIN_END = '2025-06-30'
t0 = time.time()

# ───────────────────────── 数据装载（与基线脚本同口径） ─────────────────────────
con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query(
    "select ts_code,trade_date,open,high,low,close,pct_chg,vol from kline_daily "
    "where trade_date>=? order by ts_code,trade_date", con, params=(START,))
con.close()
k = k[k['ts_code'].isin(keep)].reset_index(drop=True)
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
# 累计净值比值口径：cp = Π(1+r)，不用 close[t]/close[t-1]
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()

# 环境四态（滚动分位，反前视）
k['lim'] = k['ts_code'].map(lambda ts: 19.5 if str(ts).startswith(('300', '301', '688')) else 9.8)
lim_a, r_a, td_a = k['lim'].to_numpy(), k['r'].to_numpy(), k['trade_date'].to_numpy()
daily = {}
lu_vals, code_a0 = k['pct_chg'].to_numpy(), k['ts_code'].to_numpy()
for i in range(len(k)):
    e = daily.setdefault(td_a[i], [0, 0, 0])
    if code_a0[i] and lu_vals[i] >= lim_a[i]:
        e[0] += 1
    if r_a[i] > 0:
        e[1] += 1
    elif r_a[i] < 0:
        e[2] += 1
stats = [DailyMarketStat(trade_date=d, limit_up=v[0], adv=v[1], dec=v[2])
         for d, v in sorted(daily.items())]
regime = pd.DataFrame(rolling_regime_series(stats, window=250, min_periods=60))
state_of = dict(zip(regime['trade_date'], regime['state']))

code_a, open_a, high_a, low_a, close_a, fwd5_a = (
    k['ts_code'].to_numpy(), k['open'].to_numpy(), k['high'].to_numpy(),
    k['low'].to_numpy(), k['close'].to_numpy(), k['fwd5'].to_numpy())
pos = {(code_a[i], td_a[i]): i for i in range(len(k))}
print('数据装载 %.1fs ｜ 行 %d ｜ (code,date) 索引 %d ｜ 生产库 mode=ro' % (
    time.time() - t0, len(k), len(pos)))


def exit_of(code, d, hold, stop_pct):
    """单笔退出收益：买入日收盘价建仓，持有 hold 日；与基线脚本同代码路径（exit_rules.exit_return）。"""
    i0 = pos.get((code, d))
    if i0 is None:
        return None
    nxt = [i0 + j for j in range(1, hold + 1)]
    nxt = [i for i in nxt if i < len(k) and code_a[i] == code]
    if not nxt:
        return None
    return exit_return(close_a[i0], open_a[nxt], high_a[nxt], low_a[nxt], close_a[nxt],
                       stop_pct=stop_pct, hold=hold, cost=COST).exit_ret


# ───────────────── 每期取一次低量能 top20（选股与退出解耦，退出按组合参数重算） ─────────────────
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
    # 实现侧配置口径：pct_cap / soft_weight 取自 three_piece_config
    res = apply_direction_filter([{"ts_code": c, "score": 0.0} for c in codes], turn_map,
                                 DirectionFilterConfig(pct_cap=CFG.DIR_FILTER_PCT,
                                                       soft_weight=1.0))
    low_pick = [r['ts_code'] for r in
                sorted(res['kept'], key=lambda r: r['score_adj'], reverse=True)[:TOPN]]
    rows.append(dict(date=d, seg=('train' if d <= TRAIN_END else 'valid'),
                     state=state_of.get(d), picks=low_pick))

print('选股 %.1fs ｜ 期数 %d（train %d / valid %d）' % (
    time.time() - t1, len(rows),
    sum(1 for r in rows if r['seg'] == 'train'), sum(1 for r in rows if r['seg'] == 'valid')))


def gate_value(state, profile):
    """闸门仓位系数：strict → 走 regime_service.position_scale（基线口径）；
    momentum → 走 three_piece_config.in_gate_stopped（生产档案口径，'仅高潮停手'）。"""
    if profile == 'strict':
        return position_scale(state, 'strict')
    return 0.0 if CFG.in_gate_stopped(state, profile) else 1.0


def run_combo(tag, hold, stop_pct, profile):
    """按期算 E(R) + 逐笔明细；gate 在汇总时过滤（与基线 agg 同逻辑）。"""
    per = []
    for r in rows:
        ex = [x for x in (exit_of(c, r['date'], hold, stop_pct) for c in r['picks'])
              if x is not None]
        per.append(dict(seg=r['seg'], state=r['state'], gate=gate_value(r['state'], profile),
                        er=float(np.mean(ex)) if ex else np.nan, trades=ex))
    out = {}
    for seg in ('train', 'valid'):
        s = [p for p in per if p['seg'] == seg and p['gate'] > 0]
        v = [p['er'] for p in s if not np.isnan(p['er'])]
        if not v:
            out[seg] = None
            continue
        nav = np.cumprod([1 + x for x in v])
        allt = [x for p in s for x in p['trades']]
        m = summarize_exits(allt)
        out[seg] = dict(n=len(v), er=100 * np.mean(v), cum=100 * (nav[-1] - 1),
                        dd=100 * float((nav / np.maximum.accumulate(nav) - 1).min()),
                        win=m['win_rate'], payoff=m['payoff'], trades=len(allt))
    return out


# A = 基线口径（stop 来自 exit_rules.LINE_STOP['mid']）
# B = 生产锁档口径（stop/hold 来自 three_piece_config）
# C = A 参数 + 当前生效闸门档案 momentum
COMBOS = [
    ('A DGS基线口径(H5/stop=-5%/strict)', 5, LINE_STOP['mid'], 'strict'),
    ('B 生产锁档口径(H5/stop=%+.0f%%/strict)' % (100 * CFG.STOP_PCT['mid']),
     CFG.HOLD_DAYS['mid'], CFG.STOP_PCT['mid'], 'strict'),
    ('C A参数+production档案(momentum)', 5, LINE_STOP['mid'], CFG.GATE_PROFILE),
]

print('\n参数来源：LINE_STOP[mid]=%.2f ｜ CFG.STOP_PCT=%s ｜ CFG.HOLD_DAYS=%s ｜ '
      'CFG.DIR_FILTER_PCT=%.2f ｜ CFG.GATE_PROFILE=%s' % (
          LINE_STOP['mid'], CFG.STOP_PCT, CFG.HOLD_DAYS, CFG.DIR_FILTER_PCT, CFG.GATE_PROFILE))
print('\n%-38s %-6s %5s %11s %9s %9s %9s' % (
    '组合', '分段', '期数', 'E(R)净%/期', '胜率%', '盈亏比', '回撤%'))
res = {}
for tag, hold, stop, prof in COMBOS:
    r = run_combo(tag, hold, stop, prof)
    res[tag] = r
    for seg in ('valid',):  # §三-4 只要求 valid 段
        a = r[seg]
        if a:
            print('%-38s %-6s %5d %11.3f %9.1f %9.2f %9.1f' % (
                tag, seg, a['n'], a['er'], a['win'], a['payoff'], a['dd']))

# ───────────────────────── 与基线逐项对照 ─────────────────────────
BASE = dict(er=1.187, win=45.4, payoff=1.91, dd=-11.7)
a = res[COMBOS[0][0]]['valid']
print('\n§三-4 对照表（组合 A = DGS 基线口径）：')
print('%-12s %10s %10s %10s %8s' % ('指标', '基线', '实测', '差值', '命中'))
for key, label, base_v, fmt in (('er', 'E(R)净%/期', BASE['er'], '%.3f'),
                                ('win', '逐笔胜率%', BASE['win'], '%.1f'),
                                ('payoff', '盈亏比', BASE['payoff'], '%.2f'),
                                ('dd', '最大回撤%', BASE['dd'], '%.1f')):
    got = a[key]
    print('%-12s %10s %10s %10s %8s' % (label, fmt % base_v, fmt % got,
                                        fmt % (got - base_v),
                                        '✅' if abs(got - base_v) <= 0.05 else '❌'))
print('\n口径锚定：A 的期数 n=%d（基线 gated valid 28 期）；退出规则 exit_rules.exit_return；'
      '闸门 regime_service.position_scale(strict)；方向 direction_filter(pct_cap=%.2f, w=1.0)' % (
          a['n'], CFG.DIR_FILTER_PCT))
print('总耗时 %.1fs' % (time.time() - t0))
