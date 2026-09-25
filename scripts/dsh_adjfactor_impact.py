"""DSH 亲验 v9：后复权 vs 未复权 对止损判定的影响（补 Claude Code 上一单的红线缺口）

做法：对 D 低量能组合的历史每期持仓（每 5 交易日一期、每期 20 只），逐笔用 exit_rules.exit_return
      分别按 ①未复权 ②后复权 计算退出收益（止损 −5%），统计：
        - 止损触发次数差异（假触发/漏触发）
        - 每笔收益差异分布
        - 汇总 胜率 / 盈亏比 / E(R)（成本后）
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
sys.stdout.reconfigure(encoding='utf-8')
from app.services.exit_rules import exit_return, summarize_exits, LINE_STOP

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'
REBAL = 5
TOPN = 20
HOLD = 5
COST = 0.002
STOP = LINE_STOP['mid']      # -5%

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query(
    "select ts_code,trade_date,open,high,low,close,pct_chg,vol,adj_factor from kline_daily where trade_date>=? order by ts_code,trade_date",
    con, params=(START,))
k = k[k['ts_code'].isin(keep)].reset_index(drop=True)
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['fwd5'] = gc.shift(-5) / k['cp'] - 1
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['hist_days'] = g.cumcount()

# 位置索引（用于找同股票后续 bar）
dates = sorted(k['trade_date'].unique())
rebal = dates[60::REBAL]
def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

# 为加速：建立 (ts_code -> row indices) 映射
idx_by_code = {}
for code, sub in k.groupby('ts_code', sort=False):
    idx_by_code[code] = sub.index.to_numpy()

rows = []
open_arr, high_arr, low_arr, close_arr, adj_arr, code_arr = (
    k['open'].to_numpy(), k['high'].to_numpy(), k['low'].to_numpy(),
    k['close'].to_numpy(), k['adj_factor'].to_numpy(), k['ts_code'].to_numpy())

for d in rebal:
    snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
    if len(snap) < 200:
        continue
    snap = snap.assign(sc=z(-snap['turn_proxy']))
    picks = snap.nlargest(TOPN, 'sc')
    for _, p in picks.iterrows():
        code = p['ts_code']
        idxs = idx_by_code.get(code)
        if idxs is None:
            continue
        pos = np.searchsorted(idxs, k.index[k['trade_date'] == d][0])
        # 买入当日在 idxs 内的位置
        try:
            loc = np.where(k.loc[idxs, 'trade_date'].to_numpy() == d)[0]
        except Exception:
            continue
        if len(loc) == 0:
            continue
        i0 = idxs[loc[0]]
        nxt = idxs[(loc[0] + 1):(loc[0] + 1 + HOLD)]
        if len(nxt) == 0:
            continue
        e_raw = close_arr[i0]
        e_fac = adj_arr[i0]
        raw = exit_return(e_raw, open_arr[nxt], high_arr[nxt], low_arr[nxt], close_arr[nxt],
                          adj_factors=None, stop_pct=STOP, hold=HOLD, cost=COST)
        adjd = exit_return(e_raw, open_arr[nxt], high_arr[nxt], low_arr[nxt], close_arr[nxt],
                           adj_factors=adj_arr[nxt], entry_adj_factor=e_fac,
                           stop_pct=STOP, hold=HOLD, cost=COST)
        rows.append(dict(date=d, code=code, ret_raw=raw.exit_ret, ret_adj=adjd.exit_ret,
                         stop_raw=raw.stop_triggered, stop_adj=adjd.stop_triggered))

df = pd.DataFrame(rows)
print('=== 逐笔对比：未复权 vs 后复权（止损 %d%%、持有 %d 日、含 %.1f%% 成本）===' % (STOP * 100, HOLD, COST * 100))
print('  样本笔数：%d（%d 期 × %d 只）' % (len(df), df['date'].nunique(), TOPN))
n_raw = int(df['stop_raw'].sum()); n_adj = int(df['stop_adj'].sum())
false_stop = int(((df['stop_raw']) & (~df['stop_adj'])).sum())     # 未复权误判触发
miss_stop = int(((~df['stop_raw']) & (df['stop_adj'])).sum())      # 未复权漏判触发
print('  止损触发：未复权 %d 笔 ｜ 后复权 %d 笔' % (n_raw, n_adj))
print('  ⚠️ 假触发（未复权说触发、后复权没触发）：%d 笔（%.2f%%）' % (false_stop, 100 * false_stop / len(df)))
print('  ⚠️ 漏触发（未复权说没触发、后复权触发）：%d 笔（%.2f%%）' % (miss_stop, 100 * miss_stop / len(df)))
diff = (df['ret_adj'] - df['ret_raw'])
print('  收益差异：均值 %+.4f%% ｜ 中位 %+.4f%% ｜ 最大 %+.2f%% ｜ 最小 %+.2f%% ｜ 有差异笔数 %d' % (
    100 * diff.mean(), 100 * diff.median(), 100 * diff.max(), 100 * diff.min(), int((diff.abs() > 1e-9).sum())))
print()
for label, col in (('未复权', 'ret_raw'), ('后复权', 'ret_adj')):
    s = summarize_exits(df[col].tolist())
    print('  %-6s 胜率 %5.1f%% ｜ 盈亏比 %5.2f ｜ E(R)净 %+6.3f%%/笔' % (
        label, s['win_rate'], s['payoff'], s['er']))
print('\n结论：若差异显著（尤其假触发占比高），说明**生产必须后复权**，否则止损会被除权除息打成假信号。')
