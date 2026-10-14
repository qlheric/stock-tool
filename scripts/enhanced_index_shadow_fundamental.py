# -*- coding: utf-8 -*-
"""影子策略 v2：CH-3 业绩验证版（反转 + 业绩验证因子，压低换手/小市值）。

在 enhanced_index_shadow（反转/换手/小市值）基础上，用「业绩验证因子
（毛利率环比 + 合同负债同比）」替代「换手 + 小市值」两项溢价因子，
只保留「反转 + 业绩验证」两个真 alpha 因子，落库到新表观察对比。

口径与 v1 一致：Π(1+pct_chg)、剔除最小 30% 市值 + 中段 20%~50%、softmax(scale=1.0)、60 日调仓。
point-in-time：业绩验证因子取调仓日前最新披露（ann_date ≤ 调仓日）。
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

cur.execute("""CREATE TABLE IF NOT EXISTS enhanced_index_shadow_fundamental(
    trade_date TEXT NOT NULL, ts_code TEXT NOT NULL, weight REAL,
    circ_mv REAL, turnover_rate REAL, gross_margin_qoq REAL, contract_liab_yoy REAL,
    PRIMARY KEY(trade_date, ts_code))""")
con.commit()

# 反转 + 市值 + 换手（与 v1 相同的选股范围）
rows = cur.execute(
    "SELECT k.ts_code, k.trade_date, "
    "  (EXP(SUM(LOG(1+k.pct_chg/100.0)) OVER w2) - 1) * 100 AS past20, "
    "  d.circ_mv, d.turnover_rate "
    "FROM kline_daily k JOIN daily_basic_hist d ON k.ts_code=d.ts_code AND k.trade_date=d.trade_date "
    "WHERE d.circ_mv IS NOT NULL AND d.turnover_rate IS NOT NULL "
    "WINDOW w2 AS (PARTITION BY k.ts_code ORDER BY k.trade_date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)").fetchall()

latest = cur.execute("select max(trade_date) from daily_basic_hist").fetchone()[0]

T_last = cur.execute("select max(trade_date) from enhanced_index_shadow_fundamental").fetchone()[0]
if T_last is not None:
    elapsed = cur.execute(
        "select count(*) from (select distinct trade_date from daily_basic_hist "
        "where trade_date > ? and trade_date <= ?)", (T_last, latest)).fetchone()[0]
    if elapsed < 60:
        print("距上次调仓 %d 交易日 < 60，跳过（上次 %s，今日 %s）" % (elapsed, T_last, latest))
        sys.exit(0)

print("最新可调仓日 = %s" % latest)

# 业绩验证因子：每股票 ann_date ≤ latest 的最新一条（point-in-time，Python 去重避免 SQL 子查询 O(n²)）
_latest = {}
for ts, ann, gm, cl in cur.execute(
    "SELECT ts_code, ann_date, gross_margin_qoq, contract_liab_yoy FROM fundamental_factor "
    "WHERE ann_date <= ? AND gross_margin_qoq IS NOT NULL AND contract_liab_yoy IS NOT NULL",
    (latest,)).fetchall():
    cur_f = _latest.get(ts)
    if cur_f is None or ann > cur_f[0]:
        _latest[ts] = (ann, gm, cl)
fund = {ts: (gm, cl) for ts, (_, gm, cl) in _latest.items()}
print("业绩验证因子覆盖股票数:", len(fund))

by_date = defaultdict(list)
for ts, d, past20, cmv, turn in rows:
    if past20 is None or cmv is None or cmv <= 0 or ts not in fund:
        continue
    gm, cl = fund[ts]
    by_date[d].append({
        "ts": ts, "rev": -past20, "cmv": cmv, "turn_rate": turn,
        "gm": gm, "cl": cl,
    })


def zscore(vals):
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    return [(x - m) / sd if sd else 0.0 for x in vals]


def rank_norm(vals):
    """截面排名标准化 0~1（对 winsorize 截尾值/离群值免疫，比 z-score 稳健）。"""
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    for r, i in enumerate(order):
        ranks[i] = (r + 1) / n
    return ranks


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
    revs = [r["rev"] for r in seg]
    gms = [r["gm"] for r in seg]
    cls = [r["cl"] for r in seg]
    # 反转 + 业绩验证（毛利率环比 + 合同负债同比，rank 标准化等权，免疫截尾离群值）
    z_rev = rank_norm(revs)
    z_gm = rank_norm(gms)
    z_cl = rank_norm(cls)
    zc = [a + (b + c) for a, b, c in zip(z_rev, z_gm, z_cl)]
    w = [math.exp(1.0 * z) for z in zc]
    sw = sum(w)
    out = []
    for r, wi in zip(seg, w):
        out.append((d, r["ts"], round(wi / sw, 6), r["cmv"], r["turn_rate"], r["gm"], r["cl"]))
    return out


holdings = build_holdings(latest)
if not holdings:
    print("✗ 最新交易日样本不足，未落库")
    sys.exit(1)

cur.execute("DELETE FROM enhanced_index_shadow_fundamental WHERE trade_date = ?", (latest,))
cur.executemany(
    "INSERT INTO enhanced_index_shadow_fundamental(trade_date, ts_code, weight, circ_mv, turnover_rate, gross_margin_qoq, contract_liab_yoy) "
    "VALUES(?,?,?,?,?,?,?)", holdings)
con.commit()

n = cur.execute("select count(*), sum(weight) from enhanced_index_shadow_fundamental where trade_date=?", (latest,)).fetchone()
top = cur.execute("select ts_code, weight, gross_margin_qoq, contract_liab_yoy from enhanced_index_shadow_fundamental where trade_date=? order by weight desc limit 8", (latest,)).fetchall()
print("业绩验证版影子持仓 %d 只，权重和 %.4f" % (n[0], n[1]))
for t in top:
    print("  %s  weight=%.4f  gm_qoq=%.2f  cl_yoy=%.2f" % t)
con.close()
