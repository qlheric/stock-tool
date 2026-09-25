# -*- coding: utf-8 -*-
"""K 线补拉进度 + 21:00 兜底链状态（只读）"""
import datetime as dt
import re
import sqlite3

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
LOG = r"G:\workagent1\stock-tool\logs\data-20260924.log"
T = "2026-09-24"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()

print("测刻 =", dt.datetime.now().strftime("%H:%M:%S"))
k = c.execute("SELECT count(*) FROM kline_daily WHERE trade_date=?", (T,)).fetchone()[0]
print("  今日 K 线 = {} / 全市场活跃 5568  ⇒ 缺 {}".format(k, 5568 - k))
ind = c.execute("SELECT count(*) FROM indicator_daily WHERE trade_date=?", (T,)).fetchone()[0]
print("  今日 指标 = {}".format(ind))
evo = c.execute("SELECT count(*) FROM strategy_evolution WHERE trade_date=?", (T,)).fetchone()[0]
print("  今日 进化 = {}".format(evo))

# 缺口按板块（判断是否已推进到 688/920）
have = {r[0] for r in c.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (T,))}
allc = {r[0] for r in c.execute("SELECT ts_code FROM stock_basic WHERE is_active=1")}
miss = allc - have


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


from collections import Counter  # noqa: E402
bm = Counter(board(x) for x in miss)
tot = Counter(board(x) for x in allc)
print("\n  缺口按板块：")
for b in sorted(tot):
    print("     {:<6s} 缺 {:>5d} / {:>5d}  ({:.0f}%)".format(b, bm.get(b, 0), tot[b], bm.get(b, 0) / tot[b] * 100))
con.close()

print("\n== 21:00 之后的任务起止（看兜底链走到哪）==")
lines = open(LOG, encoding="utf-8", errors="replace").readlines()
for l in lines:
    if l[:19] >= "2026-09-24 21:00:00" and ("任务开始" in l or "任务结束" in l):
        print("   " + l.strip()[:130])

print("\n== 近 3 分钟日志尾 ==")
for l in lines[-6:]:
    print("   " + l.rstrip()[:135])
