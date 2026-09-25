# -*- coding: utf-8 -*-
"""雷群排查：列出所有启用任务的 cron/interval，并算出「同刻启动」的碰撞。"""
import datetime
import json
import os
import re
from collections import defaultdict

p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))


def minutes_of(cron):
    """把 5 段 cron 的 minute 字段展开成集合（含 */n 形式）。"""
    parts = cron.split()
    if len(parts) != 5:
        return None
    m = parts[0]
    out = set()
    for tok in m.split(","):
        if tok == "*":
            return set(range(60))
        if tok.startswith("*/"):
            step = int(tok[2:])
            return set(range(0, 60, step))
        if "-" in tok:
            a, b = tok.split("-")
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(tok))
    return out


rows = []
for j in d:
    s = j.get("schedule") or {}
    if not s.get("enabled"):
        continue
    cr = (s.get("cron") or "").strip()
    iv = s.get("intervalMinutes")
    title = (j.get("title") or "")[:46]
    rows.append((title, cr, iv, j.get("kind"), j.get("id")))

print("== 启用任务中所有带 cron 的（按 minute 字段）==")
for title, cr, iv, kind, jid in sorted(rows, key=lambda r: (r[1] or "", r[0])):
    if cr:
        print("  {:<46s} {:<22s} kind={}".format(title, cr, kind))

print("\n== 按「分钟」统计：哪些分钟会撞多个任务（只看 cron，不含 interval 任务）==")
by_min = defaultdict(list)
for title, cr, iv, kind, jid in rows:
    if not cr:
        continue
    ms = minutes_of(cr)
    if ms is None or len(ms) == 60:
        continue
    for m in ms:
        by_min[m].append(title)

for m in sorted(by_min):
    if len(by_min[m]) >= 2:
        print("  第 {:2d} 分 × {} 个：".format(m, len(by_min[m])))
        for t in by_min[m]:
            print("        -", t)

print("\n== 每 5 / 10 分钟固定触发的（不受 cron 错峰影响，但会叠加在 :00/:30）==")
for title, cr, iv, kind, jid in rows:
    if not cr and iv:
        print("  {:<46s} interval={} min  kind={}".format(title, iv, kind))
    elif cr in ("*/5 * * * *", "*/10 * * * *"):
        print("  {:<46s} {:<22s} kind={}".format(title, cr, kind))
