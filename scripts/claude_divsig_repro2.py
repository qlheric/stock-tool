# -*- coding: utf-8 -*-
"""
除权签名复现探针 v2 —— 跨日口径。只读生产库，禁止任何写入。

v1 结论：close/pre_close - 1 与 pct_chg/100 在 1e-6 内处处相等
        → pre_close 本身已被除权调整，同日口径测不出除权。

真正的除权签名是**跨日**：close[t]/close[t-1] - 1  vs  pct_chg[t]/100
（除权日 close 断层，而 pct_chg 已做除权调整 → 两者不等）

本脚本：
  1) 复现 DSH 梯度 1%/0.5%/0.2%/0.1%/0.05% -> 83/125/167/180/187 行
  2) 定位 111 行（log:14）对应的阈值
  3) 定位 36,400 行 / 0.915% / 2,410 只 对应的阈值与分母
"""
import sqlite3

PROD = "G:/workagent1/stock-tool/data/stock_tool.db"
con = sqlite3.connect("file:" + PROD + "?mode=ro", uri=True)
cur = con.cursor()

cur.execute(
    "SELECT ts_code, trade_date, close, pct_chg, pre_close FROM kline_daily "
    "ORDER BY ts_code, trade_date"
)
rows = cur.fetchall()
tot_all = cur.execute("SELECT count(*) FROM kline_daily").fetchone()[0]

# 跨日比较：同股票相邻两行
diffs = []          # (abs_diff, ts_code)
tot_cmp = 0
n_null = 0
prev_code, prev_close = None, None
for code, dt, close, chg, pre in rows:
    if code != prev_code:
        prev_code, prev_close = code, close
        continue
    if close is None or chg is None or prev_close in (None, 0):
        n_null += 1
    else:
        r = close / prev_close - 1.0
        diffs.append((abs(r - chg / 100.0), code))
        tot_cmp += 1
    prev_close = close

print("=== 分母口径（跨日）===")
print("  kline_daily 总行数              =", tot_all)
print("  可跨日比较行数(非每股首行)      =", tot_cmp)
print("  因 NULL 跳过                    =", n_null)
print("  跨日比较涉及 ts_code            =", len(set(c for _, c in diffs)))
print()

GRAD = [0.01, 0.005, 0.002, 0.001, 0.0005]
print("=== DSH 梯度复现：|close[t]/close[t-1]-1 - pct_chg[t]/100| > 阈值 ===")
for t in GRAD:
    n = sum(1 for v, _ in diffs if v > t)
    codes = len(set(c for v, c in diffs if v > t))
    print("  阈值 %-8s -> %5d 行  %5d 只  (%.4f%%)"
          % (str(t), n, codes, 100.0 * n / tot_cmp))
print()

print("=== 微阈值扫描：定位 111 行 / 36,400 行 ===")
for t in [0.02, 0.01, 0.008, 0.007, 0.006, 0.005, 0.004, 0.003, 0.002,
          0.0015, 0.001, 0.0007, 0.0005, 0.0003, 0.0002, 0.0001,
          5e-5, 2e-5, 1e-5, 5e-6, 1e-6, 5e-7, 0.0]:
    n = sum(1 for v, _ in diffs if v > t)
    codes = len(set(c for v, c in diffs if v > t))
    print("  阈值 %-9s -> %7d 行  %5d 只  (%.4f%%)"
          % (str(t), n, codes, 100.0 * n / tot_cmp))
print()

# 只用 pct_chg 非零样本（有些脚本会剔除涨跌停/停牌日）
print("=== 变体：仅 pct_chg != 0 的行（分母=有实际涨跌的交易日）===")
cur.execute(
    "SELECT count(*) FROM kline_daily WHERE pre_close IS NOT NULL AND pct_chg IS NOT NULL AND pct_chg != 0"
)
print("  分母 =", cur.fetchone()[0])
con.close()
