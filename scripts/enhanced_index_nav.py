# -*- coding: utf-8 -*-
"""影子净值跟踪 v1：每日算「最近调仓日持仓」的加权日收益 vs 基准（市值段等权），落库 nav。

每日盘后跑一次，累积成净值序列供观察。
  · 策略日收益 = Σ weight(持仓) × pct_chg(持仓股, 当日) —— pct_chg 单日正确口径
  · 基准日收益 = 市值段（剔除最小30%壳 + 20%~50%）等权 pct_chg
落库：enhanced_index_nav(trade_date, strategy_ret, benchmark_ret, excess_ret)
"""
from __future__ import annotations

import sqlite3
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect(DB)
cur = con.cursor()

cur.execute("""CREATE TABLE IF NOT EXISTS enhanced_index_nav(
    trade_date TEXT PRIMARY KEY, strategy_ret REAL, benchmark_ret REAL, excess_ret REAL)""")
con.commit()

# 最近调仓日 + 持仓
T = cur.execute("select max(trade_date) from enhanced_index_shadow").fetchone()[0]
hold = dict(cur.execute("select ts_code, weight from enhanced_index_shadow where trade_date=?", (T,)).fetchall())

# 最新交易日（daily_basic_hist 有数据的）
D = cur.execute("select max(trade_date) from daily_basic_hist").fetchone()[0]

# 已落 nav 的最新日期
done = cur.execute("select max(trade_date) from enhanced_index_nav").fetchone()[0]

# 基准成分：市值段（剔除最小30% + 20%~50%）
recs = cur.execute(
    "SELECT k.ts_code, k.pct_chg, d.circ_mv FROM kline_daily k "
    "JOIN daily_basic_hist d ON k.ts_code=d.ts_code AND k.trade_date=d.trade_date "
    "WHERE k.trade_date=? AND d.circ_mv IS NOT NULL AND d.circ_mv > 0 AND k.pct_chg IS NOT NULL", (D,)).fetchall()
if not recs:
    print("✗ %s 无数据" % D)
    sys.exit(1)
recs.sort(key=lambda x: x[2])
n = len(recs)
keep = recs[int(n * 0.30):]
m = len(keep)
seg = keep[int(m * 0.20):int(m * 0.50)]
bench_ret = sum(r[1] for r in seg) / len(seg)  # 基准等权 pct_chg（%）

# 策略日收益 = 持仓加权 pct_chg（%）
pct = dict((r[0], r[1]) for r in recs)
strat_ret = 0.0
for ts, w in hold.items():
    if ts in pct:
        strat_ret += w * pct[ts]

excess = strat_ret - bench_ret
cur.execute("INSERT OR REPLACE INTO enhanced_index_nav(trade_date, strategy_ret, benchmark_ret, excess_ret) "
            "VALUES(?,?,?,?)", (D, strat_ret, bench_ret, excess))
con.commit()

cur.execute("select count(*), trade_date from enhanced_index_nav group by trade_date order by trade_date desc limit 1").fetchone()
con.close()

print("✓ 净值落库 %s：策略 %+.3f%% ｜ 基准 %+.3f%% ｜ 超额 %+.3f%%" % (D, strat_ret, bench_ret, excess))
print("  持仓调仓日 %s（%d 只），已覆盖至 %s" % (T, len(hold), D))
