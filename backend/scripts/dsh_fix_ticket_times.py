# -*- coding: utf-8 -*-
"""修正我手写错的时间戳：把 created: 对齐真实 mtime，并把文件名 HHMM 一并改正。
同时更新所有指向旧文件名的引用（Dispatch-Queue / Pending-Review / AI-Suggestions）。
只动我今晚（20260924-*）自己发的 7 张单，不碰任何他人件。
"""
import glob
import os
import re

DQ = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
SCAN_DIRS = [DQ,
             r"G:\Obsidian\AI_Project_Memory\00-Inbox\Pending-Review",
             r"G:\Obsidian\AI_Project_Memory\00-Inbox\AI-Suggestions"]

files = sorted(glob.glob(os.path.join(DQ, "20260924-*.md")))
plan = []
for f in files:
    mt = os.path.getmtime(f)
    import datetime
    dt = datetime.datetime.fromtimestamp(mt)
    stamp = dt.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    base = os.path.basename(f)
    # 20260924-HHMM-dsh-...
    m = re.match(r"^(\d{8})-(\d{4})-(.*)$", base)
    if not m:
        continue
    new_base = "{}-{}-{}".format(m.group(1), dt.strftime("%H%M"), m.group(3))
    plan.append((f, os.path.join(DQ, new_base), base, new_base, stamp, dt))

print("== 计划 ==")
for old, new, ob, nb, stamp, dt in plan:
    flag = "改名" if ob != nb else "仅改 created"
    print("  {:<56} -> {:<56} created={} [{}]".format(ob[:56], nb[:56], stamp, flag))

# 1) 先改 created: 字段
print("\n== 执行：改 created: ==")
for old, new, ob, nb, stamp, dt in plan:
    txt = open(old, encoding="utf-8").read()
    new_txt, n = re.subn(r"(?m)^created:\s*.*$", "created: " + stamp, txt, count=1)
    if n == 0:
        # 无 created 行则插到 frontmatter 第一行后
        new_txt = txt.replace("---\n", "---\ncreated: " + stamp + "\n", 1)
    with open(old, "w", encoding="utf-8", newline="") as fh:
        fh.write(new_txt)
    print("  {} -> created: {}".format(ob[:56], stamp))

# 2) 更新引用（全库扫描旧文件名）
print("\n== 执行：更新引用 ==")
refmap = {ob: nb for _, _, ob, nb, _, _ in plan if ob != nb}
if refmap:
    for d in SCAN_DIRS:
        for f in glob.glob(os.path.join(d, "*.md")):
            txt = open(f, encoding="utf-8", errors="replace").read()
            orig = txt
            for ob, nb in refmap.items():
                txt = txt.replace(ob, nb)
            if txt != orig:
                with open(f, "w", encoding="utf-8", newline="") as fh:
                    fh.write(txt)
                print("  已更新引用: {}".format(os.path.basename(f)[:64]))

# 3) 改名
print("\n== 执行：改名 ==")
for old, new, ob, nb, stamp, dt in plan:
    if ob != nb and os.path.exists(old):
        os.replace(old, new)
        print("  {} -> {}".format(ob[:56], nb[:56]))
    elif ob == nb:
        print("  {} 无需改名".format(ob[:56]))

# 4) 复核
print("\n== 复核（改名后目录实况）==")
for f in sorted(glob.glob(os.path.join(DQ, "20260924-*.md"))):
    txt = open(f, encoding="utf-8", errors="replace").read()
    c = re.search(r"(?m)^created:\s*(.*)$", txt)
    s = re.search(r"(?m)^status:\s*(.*)$", txt)
    p = re.search(r"(?m)^priority:\s*(.*)$", txt)
    print("  {:<56} created={} status={} {}".format(
        os.path.basename(f)[:56], c.group(1) if c else "?", s.group(1) if s else "?", p.group(1) if p else ""))
