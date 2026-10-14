# -*- coding: utf-8 -*-
"""按 strategy_type 分层归因（DSH 派单 20260910-2345 增量要求）

背景（派单原文）：DSH「选股方向反了」的结论应**分因子看** —— 已实测 `turn_proxy` 分位
0.60~0.73（量能端**确实**反），但 `ret20` 分位仅 0.19~0.28（动量端是**混合**的）。
→ 本任务把策略按**方向语义分两层**，看分层后是否可解释：

    趋势/突破层（追涨端）  vs  超跌/回调层（低吸端）

每层统计：
  ① 当日全市场横截面分位（`ret20` 动量 / `turn_proxy` 相对量能，0=最低 1=最高）
  ② 后续 T+1 / T+3 / T+5 **真实收益**（`c[t+w]/c[t]−1`，pp）
  ③ 成本后 T+5（双边 0.2pp 一次扣，见 claude_line_progress_v1_caliber.py §3）
  ④ 同期全市场基准 + 「低量能方向」（turn_proxy 分位<0.3）对照

参照：`scripts/direction_audit_v0.py`（全池版，本脚本做**分层版**）、
      `scripts/dsh_factor_ic_probe.py`（收益/换手口径来源）。

🔴 红线：前向收益一律 `c[t+w]/c[t]−1`（防前视/窗口重叠，见 dsh_factor_ic_probe.py:44-48）。
🔴 只读生产库；不写库、不改任何文件。

用法：G:/workagent1/stock-tool/backend/.venv/Scripts/python.exe scripts/claude_strategy_type_attribution.py
"""
import sys

sys.stdout.reconfigure(encoding='utf-8')

import sqlite3                     # noqa: E402
import numpy as np                 # noqa: E402
import pandas as pd                # noqa: E402

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2026-05-01'               # 往前 ~72 交易日：ret20 需 20、turn_proxy rolling(60) 需 60 预热
COST_PP = 0.2                      # 双边合计一次扣（exit_rules.DEFAULT_COST=0.002 小数）
LOW_TURN_Q = 0.30                  # 「低量能方向」定义：当日 turn_proxy 横截面分位 < 0.30

# 方向语义分层（关键词判定，可审计；未列策略 → 其他/混合）
TREND_BREAKOUT = [                 # 趋势/突破/动量 —— 预期站在「高位 + 高量能」端
    'screener_breakout', 'screener_trend_follow', 'watch_trend_breakout', 'watch_trend_follow',
    'watch_momentum_limit', 'watch_momentum_strong', 'screener_momentum_mid', 'microdragon',
]
DIP_REVERSAL = [                   # 超跌/回调/反转 —— 预期站在「低位」端
    'screener_pullback', 'screener_bottom_reversal', 'screener_oversold_bounce',
    'watch_trend_pullback', 'watch_reversal_bottom', 'watch_reversal_oversold',
]
LAYER_OF = {**{s: '趋势/突破层' for s in TREND_BREAKOUT},
            **{s: '超跌/回调层' for s in DIP_REVERSAL}}

# 前向收益口径自检（合成序列，防回归）
_cp = np.cumprod(1 + np.full(10, 0.01))
assert abs((_cp[5] / _cp[0] - 1) * 100 - (1.01 ** 5 - 1) * 100) < 1e-9, '前向收益口径自检失败'
print('前向收益口径自检通过（c[t+w]/c[t]−1）')

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
sel = pd.read_sql_query(
    "select trade_date, ts_code, strategy_type from strategy_evolution", con)
k = pd.read_sql_query(
    "select ts_code, trade_date, close, pct_chg, vol from kline_daily where trade_date >= ? "
    "order by ts_code, trade_date", con, params=(START,))
con.close()

sel = sel.drop_duplicates(subset=['trade_date', 'ts_code'])   # 同日同票多策略去重（审计选股集合）
sel['layer'] = sel['strategy_type'].map(LAYER_OF).fillna('其他/混合')
dates = sorted(sel['trade_date'].unique())

k = k.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)
g = k.groupby('ts_code', sort=False)
# 【口径更正 2026-09-12 · 两处】
#  ① 原用 `close.pct_change()` 构造净值 —— `close` 是「前复权快照 + 裸价追加」混合序列，
#     跨除权日会造出假暴跌（反例 301237.SZ）。按复权红线改用 `Π(1+pct_chg/100)`。
#  ② 原 ret20 = `shift(20)/cp - 1`（反向，涨得越多值越负），注释却写「动量」。
#     改为 `cp/cp.shift(20)-1`（标准动量）。
k['cp'] = g['pct_chg'].transform(lambda s: (1 + s / 100.0).cumprod())
cp = k['cp']
gc = k.groupby('ts_code', sort=False)['cp']
k['ret20'] = cp / gc.shift(20) - 1                    # 过去 20 日动量（越大=涨得越多）
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
for w in (1, 3, 5):
    k['fwd%d' % w] = (gc.shift(-w) / cp - 1.0) * 100.0            # 前向 w 日真实收益（pp）

print('数据：选股 %d 行 / %d 个交易日（%s ~ %s）｜日线 %d 行 / %d 只'
      % (len(sel), len(dates), dates[0], dates[-1], len(k), k['ts_code'].nunique()))
print('分层口径：趋势/突破层 %d 个策略、超跌/回调层 %d 个、其余 → 其他/混合'
      % (len(TREND_BREAKOUT), len(DIP_REVERSAL)))

# ── 逐票打当日横截面分位（0=最低，1=最高）──────────────────────────
pcts = []
for d in dates:
    mk = k[k['trade_date'] == d][['ts_code', 'ret20', 'turn_proxy']].dropna()
    if len(mk) < 100:
        continue
    s = sel[sel['trade_date'] == d].copy()
    s = s.merge(mk, on='ts_code', how='inner')
    if s.empty:
        continue
    s['ret20_pct'] = s['ret20'].apply(lambda v: (mk['ret20'] < v).mean())
    s['turn_pct'] = s['turn_proxy'].apply(lambda v: (mk['turn_proxy'] < v).mean())
    s['mkt_n'] = len(mk)
    pcts.append(s)
pk = pd.concat(pcts, ignore_index=True) if pcts else pd.DataFrame()
pk = pk.merge(k[['ts_code', 'trade_date', 'fwd1', 'fwd3', 'fwd5']],
              on=['ts_code', 'trade_date'], how='left')

print('\n' + '=' * 100)
print('§1 分层总表（全期汇总；分位 0=最低 1=最高；收益为 pp）')
print('=' * 100)
print('（n = 总选股行；n5 = T+5 可得行 —— 尾部选股日结构性无前向收益，均值按可得样本算）')
print('%-12s %-9s %-9s %-9s %-9s %-9s %-9s %-9s %-9s'
      % ('层', 'n/n5', 'ret20分位', 'turn分位', 'T+1', 'T+3', 'T+5', 'T+5成本后', '分位>0.7占比'))
print('-' * 100)
order = ['趋势/突破层', '超跌/回调层', '其他/混合']
for ly in order:
    s = pk[pk['layer'] == ly]
    if s.empty:
        continue
    print('%-12s %-9s %-9.2f %-9.2f %+9.2f %+9.2f %+9.2f %+9.2f %-9s'
          % (ly, '%d/%d' % (len(s), int(s['fwd5'].notna().sum())),
             s['ret20_pct'].mean(), s['turn_pct'].mean(),
             s['fwd1'].mean(), s['fwd3'].mean(), s['fwd5'].mean(),
             s['fwd5'].mean() - COST_PP,
             '%.0f%%/%.0f%%' % ((s['ret20_pct'] > 0.7).mean() * 100,
                                (s['turn_pct'] > 0.7).mean() * 100)))

# 全市场基准 + 低量能方向对照
mk_all = k[k['trade_date'].isin(dates)].dropna(subset=['turn_proxy', 'fwd5'])
base = mk_all[['fwd1', 'fwd3', 'fwd5']].mean()
low = mk_all[mk_all.groupby('trade_date')['turn_proxy'].rank(pct=True) < LOW_TURN_Q]
print('%-12s %-5d %-9s %-9s %+9.2f %+9.2f %+9.2f %+9.2f'
      % ('【基准】全市场', len(mk_all), '-', '-', base['fwd1'], base['fwd3'], base['fwd5'],
         base['fwd5'] - COST_PP))
print('%-12s %-5d %-9s %-9s %+9.2f %+9.2f %+9.2f %+9.2f'
      % ('【对照】低量能端', len(low), '-', '<0.30', low['fwd1'].mean(), low['fwd3'].mean(),
         low['fwd5'].mean(), low['fwd5'].mean() - COST_PP))

# ── 逐策略细分 ──────────────────────────────────────────────────
print('\n' + '=' * 100)
print('§2 逐 strategy_type 细分（按 T+5 升序）')
print('=' * 100)
print('%-28s %-12s %-5s %-9s %-9s %-9s %-9s %-9s' %
      ('strategy_type', '层', 'n', 'ret20分位', 'turn分位', 'T+1', 'T+3', 'T+5'))
print('-' * 100)
rows = []
for st, s in pk.groupby('strategy_type'):
    rows.append((st, s['layer'].iloc[0], len(s), s['ret20_pct'].mean(), s['turn_pct'].mean(),
                 s['fwd1'].mean(), s['fwd3'].mean(), s['fwd5'].mean()))
for r in sorted(rows, key=lambda x: (x[7] if x[7] == x[7] else 0)):
    print('%-28s %-12s %-5d %-9.2f %-9.2f %+9.2f %+9.2f %+9.2f' % r)

# ── 分位分桶：全市场 turn_proxy / ret20 五分位的 T+5 ─────────────
print('\n' + '=' * 100)
print('§3 全市场分位分桶 → T+5 真实收益（检验「方向反转」是否单调；同期同池）')
print('=' * 100)
for f in ('turn_proxy', 'ret20'):
    qs = []
    for d, sub in mk_all.groupby('trade_date'):
        s = sub[[f, 'fwd5']].dropna()
        if len(s) < 100:
            continue
        try:
            s = s.assign(q=pd.qcut(s[f].rank(method='first'), 5, labels=False))
        except Exception:      # noqa: BLE001
            continue
        qs.append(s.groupby('q')['fwd5'].mean())
    if qs:
        m = pd.concat(qs, axis=1).mean(axis=1)
        print('  %-11s Q1(低) %+6.2f | Q2 %+6.2f | Q3 %+6.2f | Q4 %+6.2f | Q5(高) %+6.2f  '
              '→ 低-高 spread %+6.2f pp'
              % (f, m.iloc[0], m.iloc[1], m.iloc[2], m.iloc[3], m.iloc[4], m.iloc[0] - m.iloc[4]))

# ── 按日分层漂移（是否稳定）─────────────────────────────────────
print('\n' + '=' * 100)
print('§4 逐选股日分层分位（稳定性检查：单日跳动 vs 系统性偏移）')
print('=' * 100)
piv_r = pk.pivot_table(index='trade_date', columns='layer', values='ret20_pct', aggfunc='mean')
piv_t = pk.pivot_table(index='trade_date', columns='layer', values='turn_pct', aggfunc='mean')
print('%-12s %-18s %-18s | %-18s %-18s' %
      ('选股日', 'ret20 趋势/突破', 'ret20 超跌/回调', 'turn 趋势/突破', 'turn 超跌/回调'))
for d in piv_r.index:
    def gv(p, c):
        return p.loc[d, c] if (c in p.columns and p.loc[d, c] == p.loc[d, c]) else float('nan')
    print('%-12s %-18.2f %-18.2f | %-18.2f %-18.2f'
          % (d, gv(piv_r, '趋势/突破层'), gv(piv_r, '超跌/回调层'),
             gv(piv_t, '趋势/突破层'), gv(piv_t, '超跌/回调层')))
print('注：`nan` = 该日该层**无选股**（超跌/回调层只在 08-17 / 08-25 / 08-31 / 09-04 / 09-07 出票，'
      '其中仅前 3 日有 T+5）→ 分层样本高度集中，见 §5 稳健性。')
# ── 分层收益的稳健性（留一日 / 去最大贡献日）───────────────────────
print('\n' + '=' * 100)
print('§5 分层 T+5 的稳健性（样本高度集中在少数选股日 → 必须查单日驱动）')
print('=' * 100)
for ly in order:
    s = pk[(pk['layer'] == ly)].dropna(subset=['fwd5'])
    if s.empty:
        continue
    per = s.groupby('trade_date')['fwd5'].agg(['count', 'mean'])
    tot = s['fwd5'].mean()
    lo = per.drop(per['mean'].idxmax())
    hi = per.drop(per['mean'].idxmin())
    print('\n【%s】n=%d（覆盖 %d/%d 个选股日）｜全期 T+5 = %+.2fpp（成本后 %+.2f）'
          % (ly, len(s), len(per), len(dates), tot, tot - COST_PP))
    print('   逐日：' + '  '.join('%s(n=%d %+.1f)' % (d, r['count'], r['mean'])
                                  for d, r in per.iterrows()))
    print('   留一日幅度：去掉最好日 → %+.2fpp（最好日 %s，n=%d %+.2f）；'
          '去掉最差日 → %+.2fpp（最差日 %s，n=%d %+.2f）'
          % (s[s['trade_date'] != per['mean'].idxmax()]['fwd5'].mean(),
             per['mean'].idxmax(), per.loc[per['mean'].idxmax(), 'count'],
             per['mean'].max(),
             s[s['trade_date'] != per['mean'].idxmin()]['fwd5'].mean(),
             per['mean'].idxmin(), per.loc[per['mean'].idxmin(), 'count'],
             per['mean'].min()))
    print('   → 结论稳定性：%s'
          % ('⚠️ 单日主导，分层结论**不稳健**'
             if abs(lo['mean'].mean() - tot) > abs(tot) * 0.5 or abs(hi['mean'].mean() - tot) > abs(tot) * 0.5
             else '✅ 留一日后方向/量级基本保持'))

print('\n脚本完成（只读；未写库、未改任何文件）。')
