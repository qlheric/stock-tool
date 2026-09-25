# -*- coding: utf-8 -*-
"""指标预计算进度与 ETA（只读，采样两次）。"""
import datetime
import sqlite3
import time

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
TARGET = 5531  # 09-22 实际覆盖，作满额参照


def count():
    con = sqlite3.connect(DB, uri=True)
    v = con.execute("SELECT count(*) FROM indicator_daily WHERE trade_date='2026-09-23'").fetchone()[0]
    con.close()
    return v


a = count()
t0 = time.time()
print(datetime.datetime.now().strftime("%H:%M:%S"), "start count =", a)
time.sleep(90)
b = count()
dt = (time.time() - t0) / 60.0
rate = (b - a) / dt if dt else 0
print(datetime.datetime.now().strftime("%H:%M:%S"), "after 90s count =", b, "delta =", b - a)
print("rate = %.1f rows/min" % rate)
rem = TARGET - b
if rate > 0:
    eta_min = rem / rate
    eta = datetime.datetime.now() + datetime.timedelta(minutes=eta_min)
    print("remaining = %d  ETA = %s (%.0f min)" % (rem, eta.strftime("%H:%M"), eta_min))
    print("进化时点 20:35 前能否就绪：", "能" if eta.hour * 60 + eta.minute <= 20 * 60 + 35 else "★不能★")
else:
    print("剩余 %d，速率 0 ⇒ 疑似停滞" % rem)
