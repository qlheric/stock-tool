# -*- coding: utf-8 -*-
"""方向审计 v1（DSH 派单 20260911-2010 第 1 项：口径修正 + strategy_type 分层重出）。

相对 v0 的两处变化：
  1) 【口径修正·核心】ret20 由 `cp.shift(20)/cp - 1`（反向）改为 `cp/cp.shift(20) - 1`（标准动量）。
     v0 把「涨幅」算成了负值，导致分位读反 —— 见 DSH 裁定与全库更正注。
  2) 【新增】按 strategy_type 分层输出分位，回答「是否某一类策略特别站在错误一侧」。

只读生产库；不写任何库；结果打印 stdout（供落 Pending-Review 证据）。
收益率一律 Π(1+pct_chg/100) 累计净值比值（复权口径铁律，禁 close 比值）。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2026-06-01'  # 往前取 ~70 交易日，保证 turn_proxy 的 rolling(60) 有充分预热

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)

# 1) 系统最近 N 个选股日的选股记录
sel = pd.read_sql_query(
    "select trade_date, ts_code, name, strategy_type from strategy_evolution order by trade_date desc",
    con)
sel = sel.drop_duplicates(subset=['trade_date', 'ts_code'])  # 同日同票多策略去重（审计选股集合，非策略计数）
dates = sorted(sel['trade_date'].unique(), reverse=True)
print('系统有选股的交易日（近 6 个）：', dates[:6])

# 2) 全市场日线（往前多取，供 rolling 60 预热）
k = pd.read_sql_query(
    "select ts_code, trade_date, close, pct_chg, vol from kline_daily where trade_date >= ? order by ts_code, trade_date",
    con, params=(START,))
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
k['ret20'] = k['cp'] / gc.shift(20) - 1                       # 过去 20 日收益（动量；越大=涨得越多）
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())  # 相对成交量


def pct_in_market(mk, code, col):
    """code 在当日全市场横截面的分位（0=最低，1=最高）。"""
    hit = mk[mk['ts_code'] == code]
    if hit.empty or pd.isna(hit[col].iloc[0]):
        return None
    return (mk[col] < hit[col].iloc[0]).mean()


print('\n=== 方向审计 v1：系统选股在当日全市场横截面的分位（0=最低，1=最高）===')
print('（ret20 分位越高 = 动量越强；turn_proxy 分位越高 = 量能越大。')
print('  若两列分位均值稳定 >0.5，即证明系统长期站在「高动量 + 高量能」端。）\n')

rows = []
strat_bucket = {}   # strategy_type -> list[(ret20_pct, turn_pct)]
for d in dates[:5]:
    sel_d = sel[sel['trade_date'] == d]
    mk = k[k['trade_date'] == d][['ts_code', 'ret20', 'turn_proxy']].dropna()
    if len(mk) < 100:
        continue
    n_sel = 0
    ret20_pcts, turn_pcts = [], []
    for _, r in sel_d.iterrows():
        rp = pct_in_market(mk, r['ts_code'], 'ret20')
        tp = pct_in_market(mk, r['ts_code'], 'turn_proxy')
        if rp is None or tp is None:
            continue
        n_sel += 1
        ret20_pcts.append(rp)
        turn_pcts.append(tp)
        st = (r['strategy_type'] or 'unknown')
        strat_bucket.setdefault(st, []).append((rp, tp))
    if not ret20_pcts:
        continue
    rp = np.array(ret20_pcts); tp = np.array(turn_pcts)
    rows.append(d)
    print('选股日 %s：全市场 %d 只，选股 %d 只' % (d, len(mk), n_sel))
    print('  ret20 分位      均值 %.2f / 中位 %.2f | >0.7 占比 %.0f%% | >0.5 占比 %.0f%%' % (
        rp.mean(), np.median(rp), (rp > 0.7).mean() * 100, (rp > 0.5).mean() * 100))
    print('  turn_proxy 分位 均值 %.2f / 中位 %.2f | >0.7 占比 %.0f%% | >0.5 占比 %.0f%%' % (
        tp.mean(), np.median(tp), (tp > 0.7).mean() * 100, (tp > 0.5).mean() * 100))

# 3) 汇总（5 个选股日合并）
all_rp = np.array([v[0] for vals in strat_bucket.values() for v in vals])
all_tp = np.array([v[1] for vals in strat_bucket.values() for v in vals])
if len(all_rp):
    print('\n=== 合计（%d 个选股日 · %d 个选股记录）===' % (len(rows), len(all_rp)))
    print('  ret20 分位      均值 %.3f / 中位 %.3f | >0.7 占比 %.1f%%' % (
        all_rp.mean(), np.median(all_rp), (all_rp > 0.7).mean() * 100))
    print('  turn_proxy 分位 均值 %.3f / 中位 %.3f | >0.7 占比 %.1f%%' % (
        all_tp.mean(), np.median(all_tp), (all_tp > 0.7).mean() * 100))

# 4) 【v1 新增】按 strategy_type 分层
print('\n=== 按 strategy_type 分层（选股记录数 ≥ 5 才列示）===')
layered = []
for st, vals in sorted(strat_bucket.items(), key=lambda x: -len(x[1])):
    if len(vals) < 5:
        continue
    a = np.array(vals)
    layered.append((st, len(vals), a[:, 0].mean(), a[:, 1].mean()))
    print('  %-22s n=%-4d ret20 分位 %.3f | turn_proxy 分位 %.3f' % (
        st, len(vals), a[:, 0].mean(), a[:, 1].mean()))
if not layered:
    print('  （无满足样本量阈值的策略类型）')

print('\n判读：若两列分位均值稳定 >0.5（尤其 >0.7），即证明系统长期站在高动量+高量能端。')
print('口径更正说明：v0 的 ret20 方向写反（cp.shift(20)/cp-1），v0 报告里的分位结论一律作废。')
con.close()
