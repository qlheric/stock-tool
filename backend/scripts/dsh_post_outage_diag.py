# -*- coding: utf-8 -*-
"""断网后快速诊断（只读）—— 按 stock-tool-recovery §0"""
import datetime as dt
import os
import sqlite3

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = "2026-09-24"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()
print("诊断刻 =", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

rows = [
    ("kline_daily", "trade_date", "今日 K 线（基准 ~5557）"),
    ("indicator_daily", "trade_date", "指标（进化前置）"),
    ("emotion_daily", "trade_date", "情绪"),
    ("strategy_evolution", "trade_date", "策略进化"),
    ("evolution_round", "trade_date", "进化轮次"),
    ("zt_pool", "trade_date", "涨停池"),
    ("tail_pick", "pick_date", "尾盘宝"),
]
for t, dcol, label in rows:
    try:
        n = c.execute("SELECT count(*) FROM {} WHERE {}=?".format(t, dcol), (T,)).fetchone()[0]
        mx = c.execute("SELECT max({}) FROM {}".format(dcol, t)).fetchone()[0]
        print("  {:<20s} {:<18s} 今日={:<6d} max={}".format(t, label, n, mx))
    except Exception as e:  # noqa: BLE001
        print("  {:<20s} ERR {}".format(t, str(e)[:50]))

print("\n  快讯今日 =", c.execute("SELECT count(*) FROM news_flash WHERE publish_time LIKE ?", (T + "%",)).fetchone()[0])
print("  news_flash 最新 =", c.execute("SELECT max(publish_time) FROM news_flash").fetchone()[0])
con.close()

print("\n== 日志文件是否还在写（睡眠后 handler 失效的判据）==")
for fn in ("sys-{}.log".format(T.replace("-", "")),
           "calc-{}.log".format(T.replace("-", "")),
           "data-{}.log".format(T.replace("-", ""))):
    p = os.path.join(r"G:\workagent1\stock-tool\logs", fn)
    if os.path.exists(p):
        st = os.stat(p)
        print("  {:<22s} {}B  mtime={}".format(fn, st.st_size,
              dt.datetime.fromtimestamp(st.st_mtime).strftime("%H:%M:%S")))
    else:
        print("  {:<22s} ❌ 不存在".format(fn))

print("\n== 指标补算入口是否存在 ==")
for p in (r"G:\workagent1\stock-tool\backend\scripts\fetch_indicators.py",
          r"G:\workagent1\stock-tool\backend\scripts\fetch_indicators\__main__.py"):
    print("  {}  {}".format("✅" if os.path.exists(p) else "❌", p))
