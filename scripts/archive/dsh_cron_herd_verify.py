# -*- coding: utf-8 -*-
"""雷群复核（精确到 时:分，区分 agent/command）：
- agent 任务（重：起真会话）同刻 >=2 → 报红
- 全量同刻 >=6 → 报黄
退出码 0 = 无红。
"""
import json
import os
import sys
from collections import defaultdict

p = os.path.expanduser("~/.dsh/timer-agent/jobs.json")
d = json.load(open(p, encoding="utf-8"))


def expand(field, lo, hi):
    out = set()
    for tok in field.split(","):
        if tok == "*":
            return set(range(lo, hi + 1))
        if tok.startswith("*/"):
            return set(range(lo, hi + 1, int(tok[2:])))
        if "-" in tok:
            a, b = tok.split("-")
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(tok))
    return out


DOW = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def slots(cron):
    f = cron.split()
    if len(f) != 5:
        return set()
    mins = expand(f[0], 0, 59)
    hrs = expand(f[1], 0, 23)
    dom = f[2]
    if f[4] != "*":  # 只算「每天都会跑」的，避免把周任务当日常
        return set()
    if dom != "*":
        return set()
    return {(h, m) for h in hrs for m in mins}


items = []
for j in d:
    s = j.get("schedule") or {}
    if not s.get("enabled"):
        continue
    cr = (s.get("cron") or "").strip()
    if not cr:
        continue
    kind = j.get("kind") or "agent"          # 缺省 = agent
    items.append((j.get("title") or "", cr, kind))

by_slot = defaultdict(list)
for title, cr, kind in items:
    for h, m in slots(cr):
        by_slot[(h, m)].append((title, kind))

print("== 同刻 >=2 个 agent 任务的时点（应为空）==")
red = 0
for (h, m) in sorted(by_slot):
    ag = [t for t, k in by_slot[(h, m)] if k == "agent"]
    if len(ag) >= 2:
        red += 1
        print("  {:02d}:{:02d} → {} 个 agent：{}".format(h, m, len(ag), " / ".join(x[:30] for x in ag)))
print("  红点 =", red)

print("\n== 同刻 >=5 个任务（含轻量）的时点 ==")
for (h, m) in sorted(by_slot):
    if len(by_slot[(h, m)]) >= 5:
        print("  {:02d}:{:02d} × {}：{}".format(
            h, m, len(by_slot[(h, m)]),
            " | ".join("{}{}".format(t[:24], "(A)" if k == "agent" else "") for t, k in by_slot[(h, m)])))

print("\n== 08:00–22:59 窗口内的重任务开局时刻表（agent 任务）==")
for (h, m) in sorted(by_slot):
    if 8 <= h <= 22:
        ag = [t for t, k in by_slot[(h, m)] if k == "agent"]
        if ag:
            print("  {:02d}:{:02d}  {}".format(h, m, " / ".join(x[:34] for x in ag)))

sys.exit(1 if red else 0)
