# -*- coding: utf-8 -*-
"""今日 K 线缺口画像（只读）：缺哪些票、有无规律、补拉是否还在动。

判据：缺口若集中某个板块/某类代码 ⇒ 大概率是单一源或单一规则问题 ⇒ 可定向补；
      若均匀散布 ⇒ 更像全量拉取被中断 ⇒ 需要重跑一轮。
"""
import collections
import datetime as dt
import os
import re
import sqlite3

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = "2026-09-24"
LOG = r"G:\workagent1\stock-tool\logs\data-20260924.log"

con = sqlite3.connect(DB, uri=True)
c = con.cursor()

have = {r[0] for r in c.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (T,))}
allc = {r[0]: r[1] for r in c.execute("SELECT ts_code, name FROM stock_basic WHERE is_active=1")}
print("stock_basic 活跃股 = {}   今日已入库 = {}   缺口 = {}".format(len(allc), len(have), len(set(allc) - have)))

miss = sorted(allc.keys() - have)


def board(code):
    p = code.split(".")[0]
    if p.startswith(("688", "689")):
        return "科创板"
    if p.startswith(("300", "301")):
        return "创业板"
    if code.endswith(".BJ"):
        return "北交所"
    if p.startswith("6"):
        return "沪主板"
    return "深主板"


print("\n== 缺口按板块分布 ==")
bm = collections.Counter(board(x) for x in miss)
tot = collections.Counter(board(x) for x in allc)
for b in sorted(tot):
    print("  {:<6s} 缺口 {:>5d} / 全市场 {:>5d}  ⇒ 缺 {:.1f}%".format(b, bm.get(b, 0), tot[b], bm.get(b, 0) / tot[b] * 100))

print("\n== 缺口按代码前缀分布（前 12）==")
pref = collections.Counter(x.split(".")[0][:3] for x in miss)
for p, n in pref.most_common(12):
    print("   {}xxx  {}".format(p, n))

print("\n== 缺口样本（前 10）==")
for x in miss[:10]:
    print("   {}  {}".format(x, allc[x]))

print("\n== 缺口是否含 ST/新股（口径线索）==")
st = [x for x in miss if "ST" in (allc[x] or "")]
nc = [x for x in miss if (allc[x] or "").startswith(("N", "C"))]
print("   含 ST 的缺口 = {}   以 N/C 开头的缺口 = {}".format(len(st), len(nc)))

con.close()

print("\n== 补拉日志：最近 20 行含 fetch 的行 ==")
if os.path.exists(LOG):
    lines = open(LOG, encoding="utf-8", errors="replace").readlines()
    tail = [l.rstrip() for l in lines if "fetch_service" in l or "akshare" in l][-20:]
    for l in tail[-12:]:
        print("   " + l[:150])
    last = lines[-1].rstrip() if lines else ""
    print("\n   data 日志最后一行 =", last[:150])
    print("   data 日志 mtime   =", dt.datetime.fromtimestamp(os.path.getmtime(LOG)).strftime("%H:%M:%S"))
