# -*- coding: utf-8 -*-
"""2026-09-24 进化前检查（只读）：链上各环节就绪度 + 关键缺口。

关注点（按重要性）：
  ① 今日 K 线覆盖率（基准 5213）—— 今天有缺口，是本次检查的头号项
  ② 20:00→20:05→20:35→20:45 链所需前置：概念/情绪/涨停池/财务/估值
  ③ 进化产物表当前状态（strategy_evolution / evolution_round）
"""
import datetime as dt
import sqlite3

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = "2026-09-24"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()
print("检查刻 =", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

print("\n" + "=" * 70)
print("① 今日 K 线覆盖率（头号项 · 基准 5213）")
print("=" * 70)
n = c.execute("SELECT count(*) FROM kline_daily WHERE trade_date=?", (T,)).fetchone()[0]
print("  今日 kline_daily = {}  ⇒ 缺口 {}（缺口率 {:.1f}%）".format(n, 5213 - n, (5213 - n) / 5213 * 100))
for d, k in c.execute("SELECT trade_date, count(*) FROM kline_daily GROUP BY trade_date "
                      "ORDER BY trade_date DESC LIMIT 5"):
    print("     {}  {:5d}".format(d, k))

print("\n" + "=" * 70)
print("② 链上各环节今日就绪度")
print("=" * 70)
items = [
    ("kline_daily", "trade_date", "日K（20:00 环节）"),
    ("indicator_daily", "trade_date", "指标（20:05 环节）"),
    ("strategy_evolution", "trade_date", "策略进化（20:35 环节）"),
    ("evolution_round", "trade_date", "进化轮次"),
    ("emotion_daily", "trade_date", "情绪（20:15 环节）"),
    ("zt_pool", "trade_date", "涨停池"),
    ("morning_pick", "pick_date", "早盘宝"),
    ("tail_pick", "pick_date", "尾盘宝"),
    ("dragon_pick", "pick_date", "微龙战法"),
    ("watch_pick", "watch_date", "观察池"),
    ("shadow_pick", "date", "影子（21:40 环节）"),
]
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
for t, dcol, label in items:
    if t not in tabs:
        print("  {:<22s} <表不存在>".format(t))
        continue
    cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
    dc = dcol if dcol in cols else next((x for x in cols if "date" in x.lower()), None)
    if not dc:
        print("  {:<22s} rows={}（无日期列）".format(t, c.execute("SELECT count(*) FROM " + t).fetchone()[0]))
        continue
    nt = c.execute("SELECT count(*) FROM {} WHERE {}=?".format(t, dc), (T,)).fetchone()[0]
    mx = c.execute("SELECT max({}) FROM {}".format(dc, t)).fetchone()[0]
    mark = "OK" if nt else ("今日空" if str(mx) == T else "最新={}".format(mx))
    print("  {:<22s} {:<18s} 今日={:<6d} max={}  [{}]".format(t, label, nt, mx, mark))

print("\n" + "=" * 70)
print("③ 财务/估值时效（财务时效刷新 / 估值时效刷新 是 19:30-20:00 环节）")
print("=" * 70)
for t in ("financial_factor", "valuation_daily", "stock_daily_basic", "daily_basic"):
    if t in tabs:
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
        dc = next((x for x in cols if "date" in x.lower()), None)
        n2 = c.execute("SELECT count(*) FROM " + t).fetchone()[0]
        mx = c.execute("SELECT max({}) FROM {}".format(dc, t)).fetchone()[0] if dc else "-"
        print("  {:<22s} rows={:<8d} max({})={}".format(t, n2, dc, mx))

print("\n" + "=" * 70)
print("④ 影子库前沿（今晚 21:40 E2 日增量会推进 1 个截面）")
print("=" * 70)
for t in ("strategy_evolution_replay", "shadow_pick"):
    if t in tabs:
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
        dc = next((x for x in cols if "date" in x.lower()), None)
        n3 = c.execute("SELECT count(*) FROM " + t).fetchone()[0]
        mx = c.execute("SELECT max({}) FROM {}".format(dc, t)).fetchone()[0]
        print("  {:<26s} rows={:<7d} max={}".format(t, n3, mx))
con.close()
