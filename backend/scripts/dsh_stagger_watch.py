# -*- coding: utf-8 -*-
"""错峰后「首轮真触发」+ 20:35 进化 的守候取证（后台跑，20:45 出结果）。"""
import datetime
import json
import os
import sqlite3
import time

TARGETS = ("Claude 派单轮询器", "CodeBuddy 轮询", "DSH Inbox Sweeper", "开放待拍台账")
WAIT_UNTIL = datetime.datetime(2026, 9, 23, 20, 46, 0)


def t(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S") if ms else "-"


while datetime.datetime.now() < WAIT_UNTIL:
    time.sleep(20)

print("== 错峰后首轮真触发（20:30 之后）=========================")
p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))
lo = datetime.datetime(2026, 9, 23, 20, 29).timestamp() * 1000
for j in d:
    ti = j.get("title") or ""
    if not any(k in ti for k in TARGETS):
        continue
    s = j.get("schedule") or {}
    print("\n### {} | cron={}".format(ti[:40], s.get("cron")))
    for e in (j.get("executions") or []):
        st = e.get("startedAt") or 0
        if st >= lo:
            print("   起 {}  止 {}  result={} exit={}".format(
                t(st), t(e.get("endedAt")), e.get("result"), e.get("exitCode")))
    print("   next = {}   status={}".format(t(s.get("nextRunAt")), j.get("status")))

print("\n== 20:35 进化 环节 ===================================")
DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()
for tbl in ("indicator_daily", "strategy_evolution", "evolution_round"):
    try:
        n = c.execute("SELECT count(*) FROM " + tbl + " WHERE trade_date='2026-09-23'").fetchone()[0]
        print("   {:20s} 今日 = {}".format(tbl, n))
    except Exception as ex:
        print("   {:20s} ERR {}".format(tbl, ex))
con.close()

LOG = r"G:\workagent1\stock-tool\logs\data-20260923.log"
print("\n-- data log 20:30 之后含 进化/指标/复盘 的行 --")
with open(LOG, "r", encoding="utf-8", errors="replace") as f:
    for line in f:
        if line[:19] >= "2026-09-23 20:30:00" and any(k in line for k in ("进化", "指标", "复盘", "失败", "ERROR", "异常")):
            print("   ", line.rstrip()[:180])
print("\nDONE", datetime.datetime.now().strftime("%H:%M:%S"))
