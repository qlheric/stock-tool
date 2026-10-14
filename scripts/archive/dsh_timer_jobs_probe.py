# -*- coding: utf-8 -*-
"""定时任务台账 + 告警表 状态探针（只读）。"""
import datetime
import json
import os
import sqlite3

p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))


def t(ms):
    if not ms:
        return "-"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M")


print("== running / failed / idle ==")
for j in d:
    if j.get("status") in ("running", "failed", "idle"):
        s = j.get("schedule") or {}
        print("  {:8s} | {:38s} | kind={:8s} | last={} | cron={} iv={}".format(
            str(j.get("status")), (j.get("title") or "")[:38],
            str(j.get("kind") or (j.get("target") or {}).get("kind")),
            t(s.get("lastTriggeredAt")), s.get("cron") or "-", s.get("intervalMinutes") or "-"))

lo = datetime.datetime(2026, 9, 23, 17, 30).timestamp() * 1000
hi = datetime.datetime(2026, 9, 23, 20, 5).timestamp() * 1000
rows = []
for j in d:
    s = j.get("schedule") or {}
    if not s.get("enabled"):
        continue
    rows.append((s.get("lastTriggeredAt") or 0, s.get("nextRunAt") or 0, j))
rows.sort(key=lambda x: -x[0])
print("\n== armed jobs, sorted by last trigger ==")
for lt, nx, j in rows[:30]:
    s = j.get("schedule") or {}
    flag = "  <<<OUTAGE-WINDOW-FIRED" if lo <= lt <= hi else ""
    cron = s.get("cron") or ("iv" + str(s.get("intervalMinutes")) + "m")
    print("  last={} next={} {:<16s} {}".format(t(lt), t(nx), cron, (j.get("title") or "")[:34] + flag))

# --- DB side ---
DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:{}?mode=ro".format(DB), uri=True)
cur = con.cursor()
tabs = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("\n== tables matching alert/emotion/mood/senti/indicator ==")
for x in tabs:
    if any(k in x.lower() for k in ("alert", "emotion", "mood", "senti", "indicator", "signal")):
        print("  ", x)
print("\n== candidate alert tables: latest rows ==")
for x in tabs:
    if "alert" in x.lower():
        cols = [c[1] for c in cur.execute("PRAGMA table_info({})".format(x))]
        tc = next((c for c in ("created_at", "created_time", "ts", "triggered_at", "alert_time") if c in cols), None)
        n = cur.execute("SELECT count(*) FROM {}".format(x)).fetchone()[0]
        mx = cur.execute("SELECT max({}) FROM {}".format(tc, x)).fetchone()[0] if tc else "n/a"
        print("  {:26s} rows={:6d} max({})={}".format(x, n, tc, mx))
con.close()
print("\nDONE", datetime.datetime.now().strftime("%H:%M:%S"))
