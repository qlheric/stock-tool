# -*- coding: utf-8 -*-
"""定时任务执行史探针：判断断网窗口(18:04-19:50)是否漏跑 / 是否补跑堆叠。"""
import datetime
import json
import os

p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))


def t(ms):
    if not ms:
        return "-"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S")


print("executions sample shape:")
for j in d:
    ex = j.get("executions") or []
    if ex:
        print(" ", json.dumps(ex[0], ensure_ascii=False)[:300])
        break

KEY = ("轮询", "Inbox", "哨兵", "Keepalive", "自学审计", "待拍台账", "探活")
print("\n== 关键常驻任务：最近 8 次执行 ==")
for j in d:
    title = j.get("title") or ""
    if not any(k in title for k in KEY):
        continue
    ex = (j.get("executions") or [])[-8:]
    print("\n### {} | status={} | enabled={}".format(title[:44], j.get("status"), (j.get("schedule") or {}).get("enabled")))
    for e in ex:
        st = e.get("status") or e.get("state")
        st_at = e.get("startedAt") or e.get("startTime") or e.get("at") or e.get("triggeredAt")
        en = e.get("endedAt") or e.get("endTime")
        dur = ""
        if st_at and en:
            dur = " {:>5.0f}s".format((en - st_at) / 1000.0)
        print("   {} -> {} {}{}".format(t(st_at), t(en), st, dur))

print("\n== failed / running 明细 ==")
for j in d:
    if j.get("status") in ("failed", "running"):
        ex = (j.get("executions") or [])[-3:]
        print("\n### {} | status={} | enabled={} | cron={} iv={}".format(
            (j.get("title") or "")[:50], j.get("status"),
            (j.get("schedule") or {}).get("enabled"),
            (j.get("schedule") or {}).get("cron"), (j.get("schedule") or {}).get("intervalMinutes")))
        for e in ex:
            print("   ", json.dumps(e, ensure_ascii=False)[:400])
