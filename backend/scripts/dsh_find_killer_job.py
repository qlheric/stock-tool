# -*- coding: utf-8 -*-
"""找出「可能杀进程」的定时任务 + 18:07 前后有无任务在跑。"""
import datetime
import json
import os

p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))


def t(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S") if ms else "-"


KILLWORDS = ("taskkill", "Stop-Process", "kill", "kill_", "killProcess", "TerminateProcess")

print("== 所有 command 任务的命令/参数（含杀进程关键字的标 ★）==")
for j in d:
    tgt = j.get("target") or {}
    cmd = (tgt.get("command") or "") + " " + (tgt.get("args") or "")
    if not cmd.strip():
        continue
    hit = "★" if any(k.lower() in cmd.lower() for k in KILLWORDS) else " "
    print("{} {:22s} | {:<44s} | {}".format(
        hit, t((j.get("schedule") or {}).get("lastTriggeredAt")), (j.get("title") or "")[:44], cmd[:150]))

print("\n== 18:00–18:15 之间有过执行的（任意状态）==")
lo = datetime.datetime(2026, 9, 23, 18, 0).timestamp() * 1000
hi = datetime.datetime(2026, 9, 23, 18, 15).timestamp() * 1000
for j in d:
    for e in (j.get("executions") or []):
        st = e.get("startedAt") or 0
        if lo <= st <= hi:
            print("  {} | {} | result={} | out={}".format(
                t(st), (j.get("title") or "")[:40], e.get("result"),
                (e.get("output") or "")[:120].replace("\n", " ")))

print("\n== 18:03–19:51 之间**本该触发但没有**的（30 分/10 分/5 分常驻）==")
for j in d:
    s = j.get("schedule") or {}
    if not s.get("enabled"):
        continue
    cr = s.get("cron") or ""
    iv = s.get("intervalMinutes")
    if not (cr in ("0,30 8-22 * * *", "5,35 8-22 * * *", "*/5 * * * *", "*/10 * * * *", "12,42 8-22 * * *") or iv):
        continue
    ex = [e.get("startedAt") for e in (j.get("executions") or []) if e.get("startedAt")]
    ex.sort()
    before = [x for x in ex if x < lo]
    after = [x for x in ex if x > hi]
    print("  {:42s} cron={:<18s} 末次前={} 首个后={}".format(
        (j.get("title") or "")[:42], cr or ("iv%s" % iv),
        t(before[-1]) if before else "-", t(after[0]) if after else "-"))
