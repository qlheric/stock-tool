# -*- coding: utf-8 -*-
"""进化链起飞前检查（只读）：
1) DB 侧：kline/indicator/evol/screener 今日就绪度
2) 日志侧：20:00 日K → 20:05 指标 → 20:35 进化 各环节是否已跑/报错
"""
import datetime
import os
import re
import sqlite3

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
LOG = r"G:\workagent1\stock-tool\logs\data-20260923.log"
TODAY = datetime.date(2026, 9, 23)

con = sqlite3.connect("file:{}?mode=ro".format(DB), uri=True)
cur = con.cursor()
tabs = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("== 表名（含 evol/screener/strategy/indicator/pick）==")
for t in tabs:
    if any(k in t.lower() for k in ("evol", "screen", "strateg", "indicat", "pick", "select", "final")):
        print("  ", t)


def col(t):
    return [c[1] for c in cur.execute("PRAGMA table_info({})".format(t))]


def show(t, datecol, extra=None):
    if t not in tabs:
        print("  {:26s} <no table>".format(t))
        return
    cols = col(t)
    dc = datecol if datecol in cols else next((c for c in cols if "date" in c.lower()), None)
    if not dc:
        print("  {:26s} rows={}".format(t, cur.execute("SELECT count(*) FROM {}".format(t)).fetchone()[0]))
        return
    n_all = cur.execute("SELECT count(*) FROM {}".format(t)).fetchone()[0]
    mx = cur.execute("SELECT max(" + dc + ") FROM " + t).fetchone()[0]
    n_today = cur.execute(
        "SELECT count(*) FROM " + t + " WHERE " + dc + " = ?", (str(TODAY),)).fetchone()[0]
    print("  {:26s} rows={:<7d} max({})={} 今日={}".format(t, n_all, dc, mx, n_today))


print("\n== 今日就绪度 ==")
for t, dc in (("kline_daily", "trade_date"), ("indicator_daily", "trade_date"),
              ("evolution_record", "trade_date"), ("screener_result", "trade_date"),
              ("daily_evolution", "trade_date"), ("strategy_pick", "trade_date"),
              ("pipeline_run", "run_date"), ("factor_panel", "trade_date")):
    show(t, dc)

print("\n== indicator_daily 今日覆盖（按列判断是否算过）==")
if "indicator_daily" in tabs:
    cols = col("indicator_daily")
    print("   cols:", ",".join(cols[:14]))
    r = cur.execute("SELECT count(*), count(distinct ts_code) FROM indicator_daily WHERE trade_date=?",
                    (str(TODAY),)).fetchall()
    print("   今日 rows/distinct:", r[0])

print("\n== 进化相关表今日明细（若有）==")
for t in tabs:
    if any(k in t.lower() for k in ("evol", "screen", "strateg")):
        cols = col(t)
        if "trade_date" in cols:
            r = cur.execute("SELECT count(*) FROM {} WHERE trade_date=?".format(t), (str(TODAY),)).fetchone()[0]
            print("  {:26s} 今日={}".format(t, r))
con.close()

print("\n== 日志：19:50 之后的关键环节 ==")
pat = re.compile(r"(任务开始|任务结束|进化|指标|日K|日k|预计算|就绪|FAILED|ERROR|错误|失败|异常)")
tail = []
with open(LOG, "r", encoding="utf-8", errors="replace") as f:
    for line in f:
        if line[:19] >= "2026-09-23 19:50:00" and pat.search(line):
            tail.append(line.rstrip())
print("  命中 {} 行，末 60 行：".format(len(tail)))
for ln in tail[-60:]:
    print("   ", ln[:190])
