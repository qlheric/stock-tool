# -*- coding: utf-8 -*-
"""定时任务健康：定位 P1 job 定义 + 最近失败执行。"""
import io
import json
import os

HOME = os.path.expanduser("~")
TJ = os.path.join(HOME, ".dsh", "timer-agent")
JOBS = os.path.join(TJ, "jobs.json")
EXEC = os.path.join(TJ, "archive", "executions-2026-09.jsonl")

raw = io.open(JOBS, encoding="utf-8").read()
data = json.loads(raw)
print("jobs.json 顶层类型 =", type(data).__name__)
if isinstance(data, dict):
    print("顶层键 =", list(data.keys())[:8])
    items = data.get("jobs") if isinstance(data.get("jobs"), list) else list(data.values())
else:
    items = data
print("条目数 =", len(items))
sample = items[0]
print("单条键 =", list(sample.keys()) if isinstance(sample, dict) else type(sample).__name__)

print("\n== 名字含 stderr / 编码 的 job ==")
for it in items:
    if not isinstance(it, dict):
        continue
    nm = str(it.get("name") or it.get("title") or "")
    if "stderr" in nm or "编码" in nm:
        print(json.dumps({k: it.get(k) for k in
                          ("id", "name", "title", "kind", "command", "args", "schedule",
                           "enabled", "archived", "lastRunAt", "lastStatus", "lastExitCode")},
                         ensure_ascii=False, indent=2))

print("\n== executions 里最后一次 exitCode != 0 ==")
last = None
with io.open(EXEC, encoding="utf-8", errors="replace") as f:
    for ln in f:
        ln = ln.strip()
        if not ln:
            continue
        try:
            o = json.loads(ln)
        except Exception:
            continue
        ec = o.get("exitCode", o.get("exit_code"))
        if ec not in (0, None, "0"):
            last = o
if last:
    keep = {k: v for k, v in last.items() if k not in ("outputTail", "stdoutTail", "stderrTail")}
    print(json.dumps(keep, ensure_ascii=False, indent=2)[:1200])
    for k in ("outputTail", "stdoutTail", "stderrTail"):
        if last.get(k):
            t = str(last[k]).replace("\r", "").replace("\n", " / ")
            print("\n%s = %s" % (k, t[:700]))
else:
    print("（未找到非零退出记录）")
