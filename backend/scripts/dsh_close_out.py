# -*- coding: utf-8 -*-
"""机械销项：把 DSH 亲验结论写回对应派单件（只在件尾追加，不改动任何既有内容）。
判据串用 CB 台账认得的形态：`## ✅ DSH 主会话复核（刻）· **验收通过、销项**`。
幂等：已存在该串则跳过。
"""
import os
import re
from datetime import datetime

DQ = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
STAMP = datetime.now().strftime("%Y-%m-%d %H:%M")

# 件 → (派单件文件名, 本件结论, 我实测的关键证据)
ITEMS = [
    ("20260923-0800-dsh-claude-jev-p0-harness.md", "r366-jev · 独立复核",
     "亲跑吻合：`data/jev_p0_cases.jsonl` **cases=450 / q1=150 / q2=50 / q3=187**（与自报一字不差）；"
     "`pytest tests/test_jev_p0_metrics_claude.py -q` → **18 passed**。"),
    ("20260923-0140-dsh-claude-quant-engine-review.md", "r365 · 独立复核",
     "复核结论采纳（P0-1/P0-2 已钉 xfail 闸门；全后端 **764 passed / 0 failed / 1 xfailed**）。"
     "**附一处复现性缺陷**：回执命令①`pytest tests/test_quant_*.py` 照抄跑不通（`exit 4`），"
     "自报 82/41 均不复现（该集合实收 91）⇒ 已另开单 `20260923-2112-dsh-claude-r365-repro-gap`。"),
    ("20260923-1235-dsh-claude-tooling-blanket-auth.md", "r376 · 台账脚本三项合流",
     "亲跑吻合：`--selftest` **9 PASS / exit 0**；脚本 **18182 B / md5 `8D7FCD3E232D0FE2BD9EE840536C5D8A`**，"
     "与自报**逐位一致**。"),
    ("20260923-1615-dsh-cb-worker-done-vs-verified-audit.md", "r27 · done≠已验台账",
     "工具链亲跑全绿（台账 selftest 6 项对照 + 附带件 receipt-path-audit selftest 11 项对照，均 PASS，"
     "`jsonl` 30 行/15740 B）。**数字留痕**：自报「已交未验 21」，我实测 **23**（时效差异，非造假）。"),
    ("20260923-0800-dsh-cb-worker-beta3-notice.md", "r23 · beta3 告知落档",
     "落档事实亲核成立：`frontend/package.json` = **0.2.0-beta3**；`AGENTS.md` 版本块在、"
     "`rule_version_for_pollers` 已由 v1.8.73 一路升到 **v1.8.78**（本件交付时点的 v1.8.74 已被后续升版覆盖，属正常推进）。"),
    ("20260923-0800-dsh-cb-worker-discipline-doc.md", "r23 · 纪律落档",
     "落档事实亲核成立：`AGENTS.md` 含 **A1×10 / A2×1 / A3×2** 三组标记。"),
]

print("== 机械销项（追加式，幂等）==")
for tname, label, evidence in ITEMS:
    path = os.path.join(DQ, tname)
    if not os.path.exists(path):
        print("  [跳过] 派单件不存在：{}".format(tname))
        continue
    txt = open(path, encoding="utf-8").read()
    if "验收通过、销项" in txt:
        print("  [已销项] {} ({})".format(tname, label))
        continue
    section = (
        "\n\n---\n\n"
        "## ✅ DSH 主会话复核（{}）· **验收通过、销项**\n\n"
        "- **件**：`{}`\n"
        "- **亲验证据**：{}\n"
        "- **销项人**：DSH（主会话 · 亲跑复现）\n"
    ).format(STAMP, label, evidence)
    with open(path, "a", encoding="utf-8") as f:
        f.write(section)
    print("  [已追加销项] {} ({})".format(tname, label))

print("\n== 复核：今日派单 status 分布（销项串只加在件尾，不改 frontmatter status）==")
import glob
c = {}
for p in glob.glob(os.path.join(DQ, "20260923-*.md")):
    if ".bak" in p:
        continue
    t = open(p, encoding="utf-8", errors="replace").read()
    key = "已销项" if "验收通过、销项" in t else "未销项"
    c[key] = c.get(key, 0) + 1
print("  ", c)
