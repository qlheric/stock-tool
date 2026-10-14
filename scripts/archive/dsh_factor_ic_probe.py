"""DSH 独立亲验：A股经典因子在我们自己 3 年数据上的横截面 IC（2024-06 ~ 2026-09）

目的：判决"要不要换赛道"——换手率/反转/低波/价值 这批因子在我们数据里到底有没有 IC。
只读生产库；不写任何库；结果打印到 stdout 并存 Drafts 笔记。
"""
import sqlite3, sys, math
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)

# 1) 股票基础信息（过滤 ST / 北交所）
basic = pd.read_sql_query(
    "select ts_code, name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])
print('基础池：%d 只（剔除 ST=%d，北交所=%d）' % (
    len(keep), int(basic['is_st'].sum()), int(basic['is_bj'].sum())))

# 2) 日线
k = pd.read_sql_query(
    "select ts_code, trade_date, close, pct_chg, vol, amount from kline_daily where trade_date >= ? order by ts_code, trade_date",
    con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k['dt'] = pd.to_datetime(k['trade_date'])
k['r'] = k['pct_chg'] / 100.0
print('日线：%d 行，%d 只股票，%s ~ %s' % (len(k), k['ts_code'].nunique(), k['trade_date'].min(), k['trade_date'].max()))

# 3) 估值（pb / pe_ttm）
v = pd.read_sql_query(
    "select ts_code, trade_date, indicator, value from valuation_daily where trade_date >= ? and indicator in ('pb','pe_ttm')",
    con, params=(START,))
v = v[v['ts_code'].isin(keep)].pivot_table(index=['ts_code', 'trade_date'], columns='indicator', values='value').reset_index()
k = k.merge(v, on=['ts_code', 'trade_date'], how='left')

g = k.groupby('ts_code', sort=False)

# ==== 收益口径（写成 cumprod 比值，避免前视泄漏）====
# 踩坑记录（DSH 2026-09-10 亲踩）：最初用 s.shift(-1).rolling(5).apply(prod) 算前向 5 日收益
#   —— rolling 的窗口是"截至当前"，shift(-1) 后窗口里只有 1 天是未来、4 天是过去 →
#   与前向收益窗口重叠 → IC 虚高到 0.92（t=202）。这不是 alpha，是泄漏。
# 正确做法：c[t] = Π(1+r_i) for i<=t，则
#   后向 w 日收益 = c[t]/c[t-w] - 1 ；前向 w 日收益 = c[t+w]/c[t] - 1
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
cp = k['cp']
gc = cp.groupby(k['ts_code'])
k['ret5'] = cp / gc.shift(5) - 1
k['ret20'] = cp / gc.shift(20) - 1
k['ret60'] = cp / gc.shift(60) - 1
k['fwd5'] = gc.shift(-5) / cp - 1        # 只用 t+1..t+5
k['fwd20'] = gc.shift(-20) / cp - 1      # 只用 t+1..t+20
k['next1'] = g['r'].shift(-1)
k['vol20'] = g['r'].transform(lambda s: s.rolling(20).std(ddof=0))
k['amp20'] = g.apply(lambda d: ((d['close'] / d['close'].shift(1) - 1).abs()).rolling(20).mean(), include_groups=False).reset_index(level=0, drop=True).sort_index()
k['amt20'] = g['amount'].transform(lambda s: s.rolling(20).mean())
k['amt_rel'] = k['amount'] / k['amt20']            # 相对成交额（换手变化代理）
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())  # 相对成交量
k['close_pos'] = (k['close'] - g['close'].transform(lambda s: s.rolling(60).min())) / \
                 (g['close'].transform(lambda s: s.rolling(60).max()) - g['close'].transform(lambda s: s.rolling(60).min()))
k['hist_days'] = g.cumcount()

# 泄漏自检：用合成序列验证 fwd5 只含未来
_t = pd.Series([0.01] * 10)
_cp = (1 + _t).cumprod()
_f = (_cp.shift(-5) / _cp - 1).dropna()
assert abs(_f.iloc[0] - ((1.01 ** 5) - 1)) < 1e-9, '前向收益口径自检失败：%s' % _f.iloc[0]
print('前向收益口径自检通过：fwd5(第1天) = %.6f（应为 (1.01^5-1)=%.6f）' % (_f.iloc[0], 1.01 ** 5 - 1))


# 6) 月末横截面
k = k.sort_values(['trade_date', 'ts_code'])
k['ym'] = k['dt'].dt.to_period('M')
month_last = k.groupby('ym')['trade_date'].max().values
snap = k[k['trade_date'].isin(month_last) & (k['hist_days'] >= 120)].copy()
print('月末截面：%d 个交易日，样本 %d 行（要求上市满 120 个交易日）' % (len(month_last), len(snap)))

FACTORS = ['ret5', 'ret20', 'ret60', 'vol20', 'amp20', 'amt_rel', 'turn_proxy', 'close_pos', 'pb', 'pe_ttm']
TARGETS = ['fwd5', 'fwd20']

def ic_stats(col, tgt):
    rows = []
    for d, dsub in snap.groupby('trade_date'):
        s = dsub[[col, tgt]].dropna()
        if len(s) < 100:
            continue
        ic = s[col].rank().corr(s[tgt].rank(), method='pearson')  # Spearman = rank 后 Pearson
        if ic == ic:
            rows.append((d, ic, len(s)))
    if not rows:
        return None
    arr = np.array([r[1] for r in rows], dtype=float)
    n = len(arr)
    mean, sd = arr.mean(), arr.std(ddof=1)
    icir = mean / sd if sd else float('nan')
    t = mean / (sd / math.sqrt(n)) if sd else float('nan')
    win = (arr > 0).mean()
    return dict(factor=col, target=tgt, months=n, ic=mean, icir=icir, t=t, pos_ratio=win)

print('\n=== 单因子横截面 IC（Spearman，月末，n≥100 只）===')
res = []
for f in FACTORS:
    for t in TARGETS:
        st = ic_stats(f, t)
        if st:
            res.append(st)
df = pd.DataFrame(res)
if not df.empty:
    df = df.sort_values(['target', 'ic'], key=lambda s: s if s.name != 'ic' else -s.abs())
    print(df.to_string(index=False, float_format=lambda x: '%.4f' % x))

# 7) 分组（按 IC 最强的因子做 5 分组前向收益）
print('\n=== 五分组平均前向收益（按各因子）===')
for f in FACTORS:
    line = []
    for t in ('fwd5',):
        qs = []
        for d, dsub in snap.groupby('trade_date'):
            s = dsub[[f, t]].dropna()
            if len(s) < 100:
                continue
            try:
                s['q'] = pd.qcut(s[f].rank(method='first'), 5, labels=False)
            except Exception:
                continue
            qs.append(s.groupby('q')[t].mean())
        if qs:
            mean_q = pd.concat(qs, axis=1).mean(axis=1)
            line.append(' / '.join('%.2f%%' % (v * 100) for v in mean_q.values))
            line.append('  低-高 spread = %.2f%%' % ((mean_q.iloc[-1] - mean_q.iloc[0]) * 100))
    print('  %-10s %s' % (f, ' | '.join(line)))
