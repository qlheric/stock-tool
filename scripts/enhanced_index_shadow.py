# -*- coding: utf-8 -*-
"""影子策略脚本 v1：CH-3 中证1000 指增（softmax 平滑权重），落库持仓供观察。

影子 = 独立于现有 18 策略进化链（不写 master_strategy、不下发 strategy_skill_weight），
只把「如果真钱跑会持有什么」落库到新表，供净值跟踪 + 观察。

口径（与 S11 亲验一致）：
  · 收益口径铁律：Π(1+pct_chg)，禁 close 比值
  · CH-3 三因子 = 反转(20日) / 换手率(低) / 小市值
  · 中证1000 指增：剔除最小 30% 市值（壳）+ 市值 20%~50% 段 + softmax 平滑权重(scale=1.0)
  · 60 日调仓
落库：enhanced_index_shadow(trade_date, ts_code, weight, circ_mv, turnover_rate)
"""
from __future__ import annotations

import math
import sqlite3
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect(DB)
cur = con.cursor()

# 建表
cur.execute("""CREATE TABLE IF NOT EXISTS enhanced_index_shadow(
    trade_date TEXT NOT NULL, ts_code TEXT NOT NULL, weight REAL,
    circ_mv REAL, turnover_rate REAL,
    PRIMARY KEY(trade_date, ts_code))""")
con.commit()

rows = cur.execute(
    "SELECT k.ts_code, k.trade_date, "
    "  (EXP(SUM(LOG(1+k.pct_chg/100.0)) OVER w2) - 1) * 100 AS past20, "
    "  d.circ_mv, d.turnover_rate "
    "FROM kline_daily k JOIN daily_basic_hist d ON k.ts_code=d.ts_code AND k.trade_date=d.trade_date "
    "WHERE d.circ_mv IS NOT NULL AND d.turnover_rate IS NOT NULL "
    "WINDOW w2 AS (PARTITION BY k.ts_code ORDER BY k.trade_date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)").fetchall()

# 最新可调仓日 = daily_basic_hist 已有数据的最后交易日（daily_basic 盘后才拉，可能滞后 kline）
latest = cur.execute("select max(trade_date) from daily_basic_hist").fetchone()[0]

# 60 日调仓判断：距上次调仓 < 60 交易日则跳过（每天跑但不重算持仓）
T_last = cur.execute("select max(trade_date) from enhanced_index_shadow").fetchone()[0]
if T_last is not None:
    elapsed = cur.execute(
        "select count(*) from (select distinct trade_date from daily_basic_hist "
        "where trade_date > ? and trade_date <= ?)", (T_last, latest)).fetchone()[0]
    if elapsed < 60:
        print("距上次调仓 %d 交易日 < 60，跳过（上次调仓 %s，今日 %s）" % (elapsed, T_last, latest))
        sys.exit(0)

print("最新可调仓日（daily_basic 有数据） = %s" % latest)

by_date = defaultdict(list)
for ts, d, past20, cmv, turn in rows:
    if past20 is None or cmv is None or cmv <= 0:
        continue
    by_date[d].append({"ts": ts, "rev": -past20, "turn": -turn, "size": -math.log(cmv), "cmv": cmv, "turn_rate": turn})


def zscore(vals):
    n = len(vals); m = sum(vals) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    return [(x - m) / sd if sd else 0.0 for x in vals]


def build_holdings(d):
    recs = by_date[d]
    if len(recs) < 200:
        return []
    recs.sort(key=lambda x: x["cmv"])
    n = len(recs)
    keep = recs[int(n * 0.30):]
    m = len(keep)
    seg = keep[int(m * 0.20):int(m * 0.50)]
    if len(seg) < 80:
        return []
    revs = [r["rev"] for r in seg]; trs = [r["turn"] for r in seg]; szs = [r["size"] for r in seg]
    zc = [a + b + c for a, b, c in zip(zscore(revs), zscore(trs), zscore(szs))]
    w = [math.exp(1.0 * z) for z in zc]  # scale=1.0
    sw = sum(w)
    out = []
    for r, wi in zip(seg, w):
        out.append((d, r["ts"], round(wi / sw, 6), r["cmv"], r["turn_rate"]))
    return out


holdings = build_holdings(latest)
if not holdings:
    print("✗ 最新交易日样本不足，未落库")
    sys.exit(1)

cur.execute("DELETE FROM enhanced_index_shadow WHERE trade_date = ?", (latest,))
cur.executemany(
    "INSERT INTO enhanced_index_shadow(trade_date, ts_code, weight, circ_mv, turnover_rate) "
    "VALUES(?,?,?,?,?)", holdings)
con.commit()

n = cur.execute("select count(*), sum(weight) from enhanced_index_shadow where trade_date=?", (latest,)).fetchone()
top = cur.execute("select ts_code, weight from enhanced_index_shadow where trade_date=? order by weight desc limit 8", (latest,)).fetchall()
con.close()

print("✓ 落库 %d 只（权重和 %.4f）" % (n[0], n[1] or 0))
print("  权重前 8：")
for ts, w in top:
    print("    %s  %.4f" % (ts, w))
