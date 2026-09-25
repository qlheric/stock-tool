# -*- coding: utf-8 -*-
"""
除权签名复现探针 —— 只读生产库，禁止任何写入。

目的：定案 "36,400 行 / 0.915% / 2,410 只" 与 DSH 梯度 83/125/167/180/187 行
      以及 log:14 的 111 行 三方不一致的口径根因。

指标定义（候选）：
  A) abs(close/pre_close - 1 - pct_chg/100)                    绝对差（单位: 收益率）
  B) abs(close/pre_close - 1 - pct_chg/100) / (1+pct_chg/100)  相对差（分母为 pct_chg 口径总值）
  C) abs(close/pre_close - 1 - pct_chg/100) / abs(pct_chg/100) 相对差（分母为 pct_chg 绝对值）
"""
import sqlite3
import sys

PROD = "G:/workagent1/stock-tool/data/stock_tool.db"

con = sqlite3.connect("file:" + PROD + "?mode=ro", uri=True)
cur = con.cursor()

# ---- 载入口径：pre_close / pct_chg 均非空（NULL 行无法参与比较）----
cur.execute(
    "SELECT close, pre_close, pct_chg FROM kline_daily "
    "WHERE pre_close IS NOT NULL AND pct_chg IS NOT NULL AND pre_close > 0"
)
rows = cur.fetchall()
tot_all = cur.execute("SELECT count(*) FROM kline_daily").fetchone()[0]
tot_cmp = len(rows)
print("=== 分母口径 ===")
print("  kline_daily 总行数                    =", tot_all)
print("  pre_close/pct_chg 双非空且 pre_close>0 =", tot_cmp)
print("  NULL 行（无法比较）                    =", tot_all - tot_cmp)
print()

# ---- 三只候选指标 ----
A, B, C = [], [], []
for close, pre, chg in rows:
    if close is None or pre == 0:
        continue
    r = close / pre - 1.0
    d = chg / 100.0
    diff = abs(r - d)
    A.append(diff)
    denom_b = 1.0 + d
    B.append(diff / abs(denom_b) if denom_b != 0 else float("inf"))
    C.append(diff / abs(d) if d != 0 else float("inf"))


def count_gt(vals, thr):
    return sum(1 for v in vals if v > thr)


THRS = [0.01, 0.005, 0.002, 0.001, 0.0005]
print("=== 指标 A：abs(close/pre_close - 1 - pct_chg/100) ===")
for t in THRS:
    n = count_gt(A, t)
    print("  阈值 %-7s -> %6d 行" % (str(t), n))
print()
print("=== 指标 B：A / (1+pct_chg/100) ===")
for t in THRS:
    n = count_gt(B, t)
    print("  阈值 %-7s -> %6d 行" % (str(t), n))
print()
print("=== 指标 C：A / abs(pct_chg/100) ===")
for t in THRS:
    n = count_gt(C, t)
    print("  阈值 %-7s -> %6d 行" % (str(t), n))
print()

# ---- 扫描微小阈值，寻找 111 / 36400 对应的阈值点 ----
print("=== 微阈值扫描（指标 A），定位 111 行 / 36400 行 ===")
for t in [1e-1, 5e-2, 2e-2, 1e-2, 5e-3, 2e-3, 1e-3, 9e-4, 5e-4, 3e-4, 2e-4, 1e-4,
          5e-5, 1e-5, 1e-6, 1e-7, 0.0]:
    n = count_gt(A, t)
    print("  阈值 %-10s -> %6d 行  (%.4f%%)" % (str(t), n, 100.0 * n / tot_cmp))
print()

# ---- 股票维度：超阈值涉及的 distinct ts_code ----
cur.execute("SELECT DISTINCT ts_code FROM kline_daily")
tot_ts = len(cur.fetchall())
print("=== 股票维度 ===")
print("  kline_daily 全部 ts_code =", tot_ts)
for t in [0.01, 0.005, 0.001, 1e-4, 1e-6]:
    cur.execute(
        "SELECT count(DISTINCT ts_code) FROM kline_daily "
        "WHERE pre_close IS NOT NULL AND pct_chg IS NOT NULL AND pre_close > 0 "
        "AND abs(close/pre_close - 1 - pct_chg/100.0) > ?",
        (t,),
    )
    print("  阈值 %-8s 涉及 ts_code = %5d 只" % (str(t), cur.fetchone()[0]))
con.close()
