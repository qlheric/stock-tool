# -*- coding: utf-8 -*-
"""方向审计 v0（DSH 派单 20260910-2345 追加规格 #2）：
量化「系统实际选出的票」在 ret20 / turn_proxy 上的当日横截面分位。
预期：若集中在高位/高量能端（高分位），即坐实「选股方向站在因子错误一侧」。

只读生产库；不写任何库；结果打印 stdout（供落 Drafts 证据）。
复用 DSH 亲验脚本 dsh_factor_ic_probe.py 的收益/换手口径（cumprod 比值防前视泄漏）。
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
# 【口径更正 2026-09-12 · 派单 20260911-2010 第 1 项】原为 `gc.shift(20)/cp - 1`，
# 算的是「20 日前相对今日」的比值减一 = 反向（涨得越多值越负），与注释「动量」相反。
# 已按 DSH 裁定改为 `cp/cp.shift(20)-1`（标准动量定义）。
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())  # 相对成交量

print('\n=== 方向审计 v0：系统选股在当日全市场横截面的分位（0=最低，1=最高）===')
print('（ret20/turn_proxy 分位越高 = 越接近「追高/高量能」端，即因子错误一侧）\n')
rows = []
for d in dates[:5]:
    sel_d = sel[sel['trade_date'] == d]
    mk = k[k['trade_date'] == d][['ts_code', 'ret20', 'turn_proxy']].dropna()
    if len(mk) < 100:
        continue
    n_sel = 0
    ret20_pcts, turn_pcts = [], []
    for _, r in sel_d.iterrows():
        hit = mk[mk['ts_code'] == r['ts_code']]
        if hit.empty:
            continue
        n_sel += 1
        ret20_pcts.append((mk['ret20'] < hit['ret20'].iloc[0]).mean())
        turn_pcts.append((mk['turn_proxy'] < hit['turn_proxy'].iloc[0]).mean())
    if not ret20_pcts:
        continue
    rp = np.array(ret20_pcts); tp = np.array(turn_pcts)
    rows.append(d)
    print('选股日 %s：全市场 %d 只，选股 %d 只' % (d, len(mk), n_sel))
    print('  ret20 分位    均值 %.2f / 中位 %.2f | >0.7 占比 %.0f%% | >0.5 占比 %.0f%%' % (
        rp.mean(), np.median(rp), (rp > 0.7).mean() * 100, (rp > 0.5).mean() * 100))
    print('  turn_proxy 分位 均值 %.2f / 中位 %.2f | >0.7 占比 %.0f%% | >0.5 占比 %.0f%%' % (
        tp.mean(), np.median(tp), (tp > 0.7).mean() * 100, (tp > 0.5).mean() * 100))

print('\n判读：若两列分位均值稳定 >0.5（尤其 >0.7 占比高），即证明系统长期站在正动量+高量能端 = 因子错误一侧。')
con.close()
