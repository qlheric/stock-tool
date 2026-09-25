# -*- coding: utf-8 -*-
"""销项两张「被台账误报为超期未交」的单（追加式，幂等）。

背景：两张单在 2026-09-23 20:1x / 20:21 就已交付（件内有回执段），
但 status 停在 acknowledged（规约要求不自置 done、由 DSH 销项）⇒ order_lifecycle 误判为「超期未交」。
本脚本只在件尾追加 DSH 销项段，不改动任何既有内容。
"""
import os
from datetime import datetime

DQ = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
STAMP = datetime.now().strftime("%Y-%m-%d %H:%M")

ITEMS = [
    ("20260923-2001-dsh-doubao-idle-evidence-overdue.md", "豆包 · 空闲自学证据行催办",
     "件内回执段 `## 豆包回执（2026-09-23 20:1x · 三件全做 · 不 self done）` —— **三件全做**；\n"
     "  收件巡检通道已代验（产物 `4,686 B` / md5 `f33593b7…` / `20:11:01`）。\n"
     "  **DSH 亲验**：`02-Agents/doubao/idle-evidence-log.md` = **106,876 B / 361 行**（09-23 计 33 行、"
     "含回补的 14 行；mtime `2026-09-24 12:37:11`，仍在持续维护）⇒ **产物面成立**。"),
    ("20260923-2012-dsh-cb-worker-idle-evidence-overdue.md", "CB-Worker · 空闲自学证据行催办",
     "件内回执段 `## 回执（CB-Worker · 2026-09-23 20:21）· 改了什么` ⇒ **已交付**。\n"
     "  **DSH 亲验**：`02-Agents/cb-worker/idle-evidence.md` = **64,935 B / 198 行**"
     "（mtime `2026-09-24 14:40:26`，最近一轮自记『`2012` = acknowledged ＋ `Rc=YES`』即已自认有回执）⇒ **产物面成立**。"),
]

for fname, label, ev in ITEMS:
    p = os.path.join(DQ, fname)
    if not os.path.exists(p):
        print("  [跳过] 不存在:", fname)
        continue
    txt = open(p, encoding="utf-8").read()
    if "验收通过、销项" in txt:
        print("  [已销项]", fname)
        continue
    section = (
        "\n\n---\n\n"
        "## ✅ DSH 主会话复核（{}）· **验收通过、销项**\n\n"
        "- **件**：`{}`\n"
        "- **亲验证据**：{}\n"
        "- **销项人**：DSH（主会话 · 亲验产物面）\n"
        "- **台账口径更正**：本件 2026-09-23 20:1x 即已交付，`status` 停在 `acknowledged` 系"
        "「不自置 done、由 DSH 销项」的规约要求所致 —— **`order_lifecycle.py` 曾将其计入「超期未交」，属误报**，\n"
        "  已另立单修正判据（`acknowledged` ＋ 有回执段 ⇒ 应计「已交未销项」，不是「超期未交」）。\n"
    ).format(STAMP, label, ev)
    with open(p, "a", encoding="utf-8") as f:
        f.write(section)
    print("  [已追加销项]", fname)
