# -*- coding: utf-8 -*-
"""今日派单销项盘点（只读）：解析派单台账状态字段。"""
import glob
import os
import re
from collections import Counter

BASE = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
PEND = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Pending-Review"

files = sorted(glob.glob(os.path.join(BASE, "20260923-*.md")))
print("今日派单（.md 主件）= {} 张\n".format(len(files)))

STATUS_PAT = re.compile(r"(?i)(status|状态|销项|签收|回执|ack|done)")
rows = []
for f in files:
    name = os.path.basename(f)
    try:
        txt = open(f, encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    head = txt[:2500]
    lines = [l.strip() for l in head.splitlines() if l.strip()]
    status = []
    for l in lines:
        if STATUS_PAT.search(l) and len(l) < 160:
            status.append(l)
        if len(status) >= 3:
            break
    rows.append((name, status))

for name, status in rows:
    print("--- {} ---".format(name))
    for s in status:
        print("     ", s[:150])
    if not status:
        print("      (首 2500 字未见 status/状态 字段)")
print("\n== 状态关键字粗分布 ==")
c = Counter()
for name, status in rows:
    joined = " | ".join(status)
    low = joined.lower()
    if "已销项" in joined or "销项" in joined and "待" not in joined:
        c["含『销项』"] += 1
    if "done" in low:
        c["含 done"] += 1
    if "pending" in low or "待" in joined:
        c["含 pending/待"] += 1
    if not joined:
        c["无状态字段"] += 1
for k, v in c.items():
    print("  {} = {}".format(k, v))

print("\n== Pending-Review 今日件（待我销项）==")
pv = sorted(glob.glob(os.path.join(PEND, "2026-09-23-*.md")))
for f in pv:
    print("  ", os.path.basename(f))
print("  今日 Pending-Review 件数 = {}".format(len(pv)))
