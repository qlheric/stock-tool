# -*- coding: utf-8 -*-
"""r23×2 数字核对 + 19 件 Pending-Review 的 ref 映射（供机械销项定位）。"""
import glob
import os
import re

PEND = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Pending-Review"
DQ = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue"
AG = r"G:\Obsidian\AI_Project_Memory\AGENTS.md"


def fm(path):
    """取 frontmatter 的 ref 行与 status。"""
    try:
        txt = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return {}
    if not txt.startswith("---"):
        return {}
    end = txt.find("\n---", 3)
    head = txt[:end] if end > 0 else txt[:2000]
    out = {}
    cur = None
    for ln in head.splitlines():
        m = re.match(r"^([a-z_]+):\s*(.*)$", ln)
        if m:
            cur = m.group(1)
            out[cur] = m.group(2).strip()
        elif cur and ln.startswith((" ", "\t")):
            out[cur] = (out[cur] + " " + ln.strip()).strip()
    return out


print("== r23 · 承重数字核对 ==")
ag = open(AG, encoding="utf-8", errors="replace").read()
print("  AGENTS.md bytes =", os.path.getsize(AG))
m = re.search(r"rule_version_for_pollers:\s*(\S+)", ag)
print("  rule_version_for_pollers =", m.group(1) if m else "未找到")
print("  含 v1.8.73 =", ag.count("v1.8.73"), " 含 v1.8.74 =", ag.count("v1.8.74"),
      " 含 v1.8.75 =", ag.count("v1.8.75"), " 含 v1.8.78 =", ag.count("v1.8.78"))
for k in ("A1", "A2", "A3"):
    print("  含 「{}」 标记 = {}".format(k, len(re.findall(r"\b" + k + r"\b", ag))))
cb_mem = r"G:\Obsidian\AI_Project_Memory\02-Agents\cb-worker\memory.md"
if os.path.exists(cb_mem):
    print("  cb-worker/memory.md bytes =", os.path.getsize(cb_mem), "(自报 40544→41696 B)")
pkg = r"G:\workagent1\stock-tool\frontend\package.json"
if os.path.exists(pkg):
    t = open(pkg, encoding="utf-8").read()
    mm = re.search(r'"version":\s*"([^"]+)"', t)
    print("  frontend/package.json version =", mm.group(1) if mm else "?")

print("\n== 19 件 Pending-Review → ref（派单件）映射 ==")
files = sorted(glob.glob(os.path.join(PEND, "2026-09-23-*.md")))
for f in files:
    meta = fm(f)
    ref = meta.get("ref", "")
    refs = [r for r in re.split(r"\s{2,}|\n", ref) if r.strip()]
    # 只挑 Dispatch-Queue 的
    dqs = [r for r in refs if "Dispatch-Queue" in r or r.strip().startswith("2026")]
    print("  {:<62s} status={:<12s} ref={}".format(
        os.path.basename(f)[:62], meta.get("status", "?"), (dqs or refs or ["—"])[0][:70]))
