# -*- coding: utf-8 -*-
"""进化链起飞前 · 项目侧逐项体检（只读）。"""
import datetime
import sqlite3

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = "2026-09-23"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print("tables =", len(tabs))

# 进化链各环节产物表（今日覆盖）
want = [
    ("kline_daily", "trade_date", "日K（20:00 环节）"),
    ("indicator_daily", "trade_date", "指标（20:05 环节）"),
    ("zt_pool", "trade_date", "涨停池"),
    ("emotion_daily", "trade_date", "情绪（20:15 环节）"),
    ("morning_pick", "trade_date", "早盘宝"),
    ("tail_pick", "trade_date", "尾盘宝"),
    ("dragon_pick", "trade_date", "微龙战法"),
    ("watch_pick", "trade_date", "观察池"),
    ("strategy_evolution", "trade_date", "策略进化（20:35 环节）"),
    ("evolution_round", "trade_date", "进化轮次"),
    ("shadow_pick", "trade_date", "影子"),
]
print("\n== 进化链产物表今日覆盖 ==")
for t, dc, label in want:
    if t not in tabs:
        print("  {:24s} {:14s} <表不存在>".format(t, label))
        continue
    cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
    dcol = dc if dc in cols else next((x for x in cols if "date" in x.lower()), None)
    if not dcol:
        print("  {:24s} {:14s} rows={} (无日期列)".format(t, label, c.execute("SELECT count(*) FROM " + t).fetchone()[0]))
        continue
    n_today = c.execute("SELECT count(*) FROM " + t + " WHERE " + dcol + "=?", (T,)).fetchone()[0]
    mx = c.execute("SELECT max(" + dcol + ") FROM " + t).fetchone()[0]
    flag = "OK" if n_today else ("空" if str(mx) != T else "?")
    print("  {:24s} {:14s} 今日={:<6d} max={} [{}]".format(t, label, n_today, mx, flag))

print("\n== screener / 预计算相关（15:45 环节）==")
for t in tabs:
    if any(k in t.lower() for k in ("screener", "precompute", "panel", "factor")):
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
        dcol = next((x for x in cols if "date" in x.lower()), None)
        n = c.execute("SELECT count(*) FROM " + t).fetchone()[0]
        extra = ""
        if dcol:
            mx = c.execute("SELECT max(" + dcol + ") FROM " + t).fetchone()[0]
            nt = c.execute("SELECT count(*) FROM " + t + " WHERE " + dcol + "=?", (T,)).fetchone()[0]
            extra = " max={} 今日={}".format(mx, nt)
        print("  {:30s} rows={}{}".format(t, n, extra))

print("\n== 20:00/20:05 环节落库证据（近 30 分钟写入行数）==")
for t, dcol in (("kline_daily", "trade_date"), ("indicator_daily", "trade_date")):
    print("  {} 今日 = {}".format(t, c.execute("SELECT count(*) FROM " + t + " WHERE " + dcol + "=?", (T,)).fetchone()[0]))

con.close()
print("\nDONE", datetime.datetime.now().strftime("%H:%M:%S"))
