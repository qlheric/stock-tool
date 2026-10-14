# -*- coding: utf-8 -*-
"""早盘宝（morning_pick）今日产出诊断（只读）。"""
import os
import re
import sqlite3
from collections import Counter

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
LOG = r"G:\workagent1\stock-tool\logs\data-20260924.log"
T = "2026-09-24"

con = sqlite3.connect(DB, uri=True)
c = con.cursor()
print("== morning_pick 按日 ==")
for d, n in c.execute("SELECT pick_date, count(*) FROM morning_pick GROUP BY pick_date "
                      "ORDER BY pick_date DESC LIMIT 8"):
    mark = "  ← 今日" if str(d) == T else ""
    print("   {}  {:4d}{}".format(d, n, mark))
cols = [r[1] for r in c.execute("PRAGMA table_info(morning_pick)")]
print("   columns =", ",".join(cols[:12]))

print("\n== 同类早盘产物（对照）==")
for t in ("tail_pick", "dragon_pick", "watch_pick"):
    dcol = "tail_date" if t == "tail_pick" else ("watch_date" if t == "watch_pick" else "pick_date")
    try:
        n = c.execute("SELECT count(*) FROM {} WHERE {}=?".format(t, dcol), (T,)).fetchone()[0]
        mx = c.execute("SELECT max({}) FROM {}".format(dcol, t)).fetchone()[0]
        print("   {:14s} 今日={:<4d} max={}".format(t, n, mx))
    except Exception as e:  # noqa: BLE001
        print("   {:14s} ERR {}".format(t, str(e)[:50]))
con.close()

print("\n== 今日日志里的任务起止（按任务名聚合）==")
starts = Counter()
ends = Counter()
last_line = {}
with open(LOG, "r", encoding="utf-8", errors="replace") as f:
    for line in f:
        m = re.search(r"任务开始: (.+?) =+", line)
        if m:
            starts[m.group(1).strip()] += 1
        m2 = re.search(r"任务结束: (.+?) =+", line)
        if m2:
            ends[m2.group(1).strip()] += 1
        m3 = re.search(r"^(\S+ \S+).*?task_id=([^ |]+)", line)
        if m3:
            last_line[m3.group(2).split("@")[0]] = (m3.group(1), line.rstrip()[:120])

print("   {:<24s} {:>5s} {:>5s}  {}".format("任务", "起", "止", "最后一次落笔"))
for name in sorted(set(list(starts) + list(ends))):
    last = last_line.get(name, ("-", ""))
    print("   {:<24s} {:>5d} {:>5d}  {}".format(name, starts[name], ends[name], last[0]))

print("\n== 可能占住调度器的长任务 ==")
for name, (ts, ln) in last_line.items():
    if "盘前" in name or "增量" in name:
        print("   {}  最后落笔 {}  {}".format(name, ts, ln[:100]))
