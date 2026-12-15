"""生产集成规格 · 第 1 步验证脚本（2026-09-11 立 · 只读生产库）

用途（对应 dispatch 0125 第 1 步）：
  ① 复核 regime_service._load_recent_stats / get_market_state 的实时取数是否与生产库对上；
  ② 止损字段接入 strategy_evolution 的一条真实记录样例（entry_price/stop_price/risk_pct/r_1d 实际值）；
  ③ 后复权前后触发差异（生产库 adj_factor 是否真有复权值）。

只读：sqlite mode=ro；不写库、不建表。
"""
import sys, sqlite3
import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.stdout.reconfigure(encoding='utf-8')

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'

# ───────── ① regime_service 实时取数复核 ─────────
print('=== ① regime_service 实时取数复核 ===')
from app.services.regime_service import get_market_state, _load_recent_stats, rolling_regime_series

stats = _load_recent_stats()
print('  读到的交易日数：%d' % len(stats))
if stats:
    s0, s1 = stats[0], stats[-1]
    print('  区间：%s ~ %s ｜ 首日 涨停%d/涨%d/跌%d ｜ 末日 涨停%d/涨%d/跌%d' % (
        s0.trade_date, s1.trade_date, s0.limit_up, s0.adv, s0.dec,
        s1.limit_up, s1.adv, s1.dec))
series = rolling_regime_series(stats, window=250)
valid = [x for x in series if x['state'] is not None]
print('  滚动四态（250 窗、min_periods=60）：有效 %d 天，最近 5 天：' % len(valid))
for x in valid[-5:]:
    print('    %s  state=%s  limit_up=%d  adv_dec=%.2f  p25=%.0f  p75=%.0f' % (
        x['trade_date'], x['state'], x['limit_up'], x['adv_dec'],
        x['p25'] or 0, x['p75'] or 0))
ms = get_market_state(mode='strict')
print('  实时闸门（最近交易日）：state=%s  scale=%s  allow=%s' % (
    ms.get('state'), ms.get('scale'), ms.get('allow')))

# ───────── ③ 后复权 vs 未复权（生产库 adj_factor 实况）─────────
print('\n=== ③ 生产库 adj_factor 实况（后复权红线前提）===')
con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
r = con.execute('select count(*), min(adj_factor), max(adj_factor), count(distinct adj_factor) from kline_daily').fetchone()
print('  kline_daily 行数 %d ｜ adj_factor min=%s max=%s distinct=%s' % r)
r2 = con.execute('select count(*) from kline_daily where adj_factor != 1.0').fetchone()
print('  adj_factor != 1.0 的行数：%d → %s' % (r2[0], '有真实复权值' if r2[0] else '全部=1.0，无真实复权值（价格应为前复权/未复权口径，需 DSH 定）'))

# ───────── ② 止损字段真实记录样例（D 低量能组合，取最近一个完整调仓日）─────────
print('\n=== ② 止损字段真实记录样例 ===')
from app.services.exit_rules import exit_return, LINE_STOP

basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query(
    "select ts_code,trade_date,open,high,low,close,vol,adj_factor from kline_daily where trade_date>=? order by ts_code,trade_date",
    con, params=('2024-06-01',))
k = k[k['ts_code'].isin(keep)].reset_index(drop=True)
g = k.groupby('ts_code', sort=False)
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()

dates = sorted(k['trade_date'].unique())
rebal = dates[60::5]

def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

idx_by_code = {c: sub.index.to_numpy() for c, sub in k.groupby('ts_code', sort=False)}
o, h, l, c, f = (k['open'].to_numpy(), k['high'].to_numpy(), k['low'].to_numpy(),
                 k['close'].to_numpy(), k['adj_factor'].to_numpy())

STOP = LINE_STOP['mid']   # 波段线 −5%（示例用 mid）
HOLD = 5
sample = None
for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200:
        continue
    picks = snap.loc[z(-snap['turn_proxy']).nlargest(20).index]
    code = picks.iloc[0]['ts_code']
    idxs = idx_by_code[code]
    loc = np.where(k.loc[idxs, 'trade_date'].to_numpy() == d)[0]
    if len(loc) == 0:
        continue
    i0 = idxs[loc[0]]
    nxt = idxs[(loc[0] + 1):(loc[0] + 1 + HOLD)]
    if len(nxt) < HOLD:
        continue
    entry = float(c[i0])
    stop_price = round(entry * (1 + STOP), 3)
    risk_pct = abs(STOP) * 100
    res = exit_return(entry, o[nxt], h[nxt], l[nxt], c[nxt],
                      adj_factors=f[nxt], entry_adj_factor=float(f[i0]),
                      stop_pct=STOP, hold=HOLD, cost=0.002)
    name = basic.loc[basic['ts_code'] == code, 'name'].iloc[0]
    sample = dict(ts_code=code, name=name, trade_date=d, entry_price=entry,
                  stop_price=stop_price, risk_pct=risk_pct,
                  exit_reason=res.exit_reason, days_held=res.days_held,
                  gross_ret=round(res.gross_ret * 100, 3), exit_ret=round(res.exit_ret * 100, 3),
                  r_1d=round(res.r_multiple, 3), adj_factor_entry=float(f[i0]))
    break

if sample:
    print('  （D 低量能组合 · 最近一个完整调仓日 · 取 1 只示例 · 波段线 −5%% 止损 · 持有 5 日 · 成本 0.2%%）')
    for kk, vv in sample.items():
        print('    %-16s = %s' % (kk, vv))
    print('  → 这就是 strategy_evolution 接入后 entry_price/stop_price/risk_pct/r_1d 四字段的实际落法')

con.close()
print('\n完成。')
