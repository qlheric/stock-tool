"""DSH 亲验 v2：方向对照组合回测——"反向选股能否打到三线目标"

问题：我们的策略池是"追涨+高量能"（正动量/高换手），而因子 IC 全为负。
      若改成"避强 + 低位 + 量能收敛"，组合层面的 胜率/盈亏比/E(R) 能否够到三线达标线（50/45/40 + 盈亏比>1.5 + E(R)>0）？

口径（全部前视安全）：
  - 每 5 个交易日调仓一次（周频），等权持有 5 日；换手=全换，按双向 0.2% 计成本（可调）。
  - 组合 A（反向/建议方向）：score = z(-ret20) + z(-turn_proxy) + z(-close_pos) 取最高 N 只。
  - 组合 B（当前/追涨方向，对照）：同 score 取最低 N 只（= 高动量高量能高位）。
  - 组合 C（纯反转）：只按 -ret20 取最高 N 只。
  - 组合 D（纯低量能）：只按 -turn_proxy 取最高 N 只。
  指标：每期组合收益、逐笔胜率、盈亏比（均盈利/均亏损）、E(R)、累计、最大回撤。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
COST = 0.002          # 双向 0.2%（佣金+印花+滑点）
REBAL = 5             # 每 5 个交易日调仓
TOPN = 20             # 组合持仓只数

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query("select ts_code,trade_date,close,pct_chg,vol,amount from kline_daily where trade_date>=? order by ts_code,trade_date", con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k['dt'] = pd.to_datetime(k['trade_date'])
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)

k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['ret20'] = k['cp'] / gc.shift(20) - 1
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['amt20'] = g['amount'].transform(lambda s: s.rolling(20).mean())
k['amt_rel'] = k['amount'] / k['amt20']
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['close_pos'] = (k['close'] - g['close'].transform(lambda s: s.rolling(60).min())) / \
                 (g['close'].transform(lambda s: s.rolling(60).max()) - g['close'].transform(lambda s: s.rolling(60).min()))
k['hist_days'] = g.cumcount()

# 泄漏自检
_t = pd.Series([0.01] * 10); _cp = (1 + _t).cumprod()
assert abs((_cp.shift(-5) / _cp - 1).dropna().iloc[0] - (1.01 ** 5 - 1)) < 1e-9
print('前向收益自检通过')

dates = sorted(k['trade_date'].unique())
rebal_dates = dates[60::REBAL]        # 留出 60 日预热
print('调仓日 %d 个：%s ~ %s' % (len(rebal_dates), rebal_dates[0], rebal_dates[-1]))

def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

def portfolio(kind):
    rows = []
    for d in rebal_dates:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][
            ['ts_code', 'ret20', 'turn_proxy', 'close_pos', 'amt_rel', 'fwd5']].dropna()
        if len(snap) < 200:
            continue
        if kind == 'reverse':
            score = z(-snap['ret20']) + z(-snap['turn_proxy']) + z(-snap['close_pos'])
        elif kind == 'chase':
            score = z(snap['ret20']) + z(snap['turn_proxy']) + z(snap['close_pos'])
        elif kind == 'rev_only':
            score = z(-snap['ret20'])
        elif kind == 'lowturn_only':
            score = z(-snap['turn_proxy'])
        else:
            raise ValueError(kind)
        pick = snap.loc[score.nlargest(TOPN).index]
        gross = pick['fwd5'].mean()
        net = gross - COST
        rows.append(dict(date=d, n=len(pick), gross=gross, net=net,
                         hit=(pick['fwd5'] > 0).mean(),
                         wins=pick.loc[pick['fwd5'] > 0, 'fwd5'], losses=pick.loc[pick['fwd5'] <= 0, 'fwd5']))
    df = pd.DataFrame(rows)
    allr = pd.concat([r['wins'] for _, r in df.iterrows()] + [r['losses'] for _, r in df.iterrows()]) if len(df) else pd.Series(dtype=float)
    pos = sum(len(r['wins']) for _, r in df.iterrows())
    tot = pos + sum(len(r['losses']) for _, r in df.iterrows())
    aw = np.mean(np.concatenate([r['wins'].values for _, r in df.iterrows()])) if pos else float('nan')
    ls = np.concatenate([np.abs(r['losses'].values) for _, r in df.iterrows()]) if tot - pos else np.array([np.nan])
    al = ls.mean() if len(ls) else float('nan')
    payoff = aw / al if al and not np.isnan(al) else float('nan')
    cum = float(np.prod(1 + df['net'].values) - 1) if len(df) else float('nan')
    nav = np.cumprod(1 + df['net'].values)
    dd = float((nav / np.maximum.accumulate(nav) - 1).min()) if len(df) else float('nan')
    per_win = float((df['net'] > 0).mean()) if len(df) else float('nan')
    return dict(kind=kind, periods=len(df), trades=tot,
                hit_rate=100 * pos / tot if tot else float('nan'),
                payoff=payoff, er_gross=100 * df['gross'].mean() if len(df) else float('nan'),
                er_net=100 * df['net'].mean() if len(df) else float('nan'),
                period_win=100 * per_win, cum=100 * cum, maxdd=100 * dd)

print('\n=== 方向对照组合回测（周频调仓、每期 %d 只、双向成本 %.1f%%）===' % (TOPN, COST * 100))
print('%-16s %5s %6s %8s %7s %9s %9s %8s %8s %8s' % ('组合', '期数', '笔数', '胜率%', '盈亏比', 'E(R)毛%', 'E(R)净%', '期胜率%', '累计%', '最大回撤%'))
out = []
for kind, label in (('reverse', 'A 反向(建议)'), ('rev_only', 'C 纯反转'), ('lowturn_only', 'D 纯低量能'), ('chase', 'B 追涨(现状)')):
    r = portfolio(kind)
    out.append(r)
    print('%-16s %5d %6d %8.1f %7.2f %9.2f %9.2f %8.1f %8.1f %8.1f' % (
        label, r['periods'], r['trades'], r['hit_rate'], r['payoff'], r['er_gross'], r['er_net'],
        r['period_win'], r['cum'], r['maxdd']))

print('\n三线达标线：胜率 短线50/波段45/长线40 % ｜ 盈亏比 >1.5 ｜ E(R) >0（成本后）')
print('注：本回测为"周频调仓组合"，与三线各自的持有窗口不同，仅用于判决"方向是否存在真 alpha"。')
