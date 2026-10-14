# -*- coding: utf-8 -*-
"""状态检查：队列 vs 归档 两份台账读数对比 + 未结单排查。"""
import io
import json
import os
import subprocess
import sys

PY = r"G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe"
SCAN = r"G:\Obsidian\AI_Project_Memory\02-Agents\cb-worker\order_lifecycle.py"
QUEUE = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
ARCH = os.path.join(QUEUE, "_archive")
TMP = os.environ.get("TEMP", ".") + r"\ql_scan.jsonl"

TERMINAL = ("已验结案", "其它终态")


def scan(q, out):
    r = subprocess.run([PY, "-X", "utf8", SCAN, "--queue", q, "--out", out],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    rows = []
    with io.open(out, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
    return rows, r.stdout


def summarize(name, rows):
    cnt = {}
    for r in rows:
        cnt[r["state"]] = cnt.get(r["state"], 0) + 1
    order = ["已验结案", "已接单未开工", "已交未销项", "已交未验", "在跑", "超期未交", "其它终态", "无状态"]
    print("\n== %s ==  件=%d" % (name, len(rows)))
    print("   " + " | ".join("%s=%d" % (k, cnt.get(k, 0)) for k in order if cnt.get(k)))
    return cnt


def show(name, rows, states):
    sel = [r for r in rows if r["state"] in states]
    print("\n-- %s · 需关注档（%d）--" % (name, len(sel)))
    for r in sorted(sel, key=lambda x: x["file"]):
        print("   [%s] %-58s st=%-12s due=%s" % (r.get("priority") or "--", r["file"][:58],
                                                 (r.get("status_raw") or "-")[:12], r.get("due") or "-"))
        if r.get("receipt_pending_note"):
            print("        ⚠ 自述未开工: %s" % r["receipt_pending_note"])
    return sel


def main():
    q_rows, _ = scan(QUEUE, TMP)
    a_rows, _ = scan(ARCH, TMP)
    cq = summarize("队列 Dispatch-Queue", q_rows)
    ca = summarize("归档 _archive", a_rows)

    show("队列", q_rows, ("超期未交", "在跑", "已交未销项", "已交未验"))
    show("归档", a_rows, ("超期未交", "在跑", "无状态"))

    # 归档里今天被动过的件（= 16:03 那批）
    today = "2026-09-25"
    moved = [r for r in a_rows if (r.get("mtime") or "").startswith(today)]
    print("\n-- 归档中 mtime 落在今天（%s）的件：%d 件 --" % (today, len(moved)))
    for r in sorted(moved, key=lambda x: x["mtime"]):
        print("   %s  %-56s state=%s" % (r["mtime"], r["file"][:56], r["state"]))


if __name__ == "__main__":
    main()
