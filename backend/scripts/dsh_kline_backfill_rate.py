# -*- coding: utf-8 -*-
"""今日 K 线补拉速率实测（只读）—— 判断 20:00 硬时点能否补齐。"""
import datetime as dt
import sqlite3
import time

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = "2026-09-24"
BASE = 5213


def n():
    con = sqlite3.connect(DB, uri=True)
    v = con.execute("SELECT count(*) FROM kline_daily WHERE trade_date=?", (T,)).fetchone()[0]
    con.close()
    return v


a = n()
t0 = time.time()
print("{}  T0  今日 kline = {}  （缺口 {}）".format(
    dt.datetime.now().strftime("%H:%M:%S"), a, BASE - a))
time.sleep(60)
b = n()
el = (time.time() - t0) / 60.0
rate = (b - a) / el if el else 0
print("{}  T+60s 今日 kline = {}  增量 = {}  速率 = {:.1f} 行/分".format(
    dt.datetime.now().strftime("%H:%M:%S"), b, b - a, rate))
rem = BASE - b
if rate > 0:
    eta_min = rem / rate
    eta = dt.datetime.now() + dt.timedelta(minutes=eta_min)
    ok = eta.hour * 60 + eta.minute <= 20 * 60
    print("  剩余 {} 行 ⇒ ETA {}（{:.0f} 分钟）⇒ 20:00 前补齐：{}".format(
        rem, eta.strftime("%H:%M"), eta_min, "✅ 能" if ok else "❌ 不能（需人工介入）"))
else:
    print("  ⚠ 速率 0 ⇒ 补拉**没有在推进**（剩余 {} 行）".format(rem))
