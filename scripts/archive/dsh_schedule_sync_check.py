# -*- coding: utf-8 -*-
"""排期权威源自检（2026-09-14 DSH 立 · 派单 `20260914-1545-dsh-schedule-authority-closeout`）。

一条命令给两个判据（都过 = 排期三处一致）：
   A. 代码镜像一致：`jobs.check_due_items_sync()` == 0 issue
      （空 = `_DUE_ITEMS` 与权威源 schedule.md 的 due_date/status 逐项一致）
   B. 两份 schedule.md 逐字一致：仓库侧 vs Vault 镜像 **SHA256 相同**

权威源裁定（09-14）：唯一权威 = 仓库侧 `G:\\workagent1\\stock-tool\\knowledge\\schedule.md`
（`jobs._SCHEDULE_MD_PATH` 硬编码指向它，`job_due_reminder` 每日 09:15 只读它）；
Vault 镜像与 `_DUE_ITEMS` 均为副本 ⇒ 见 skill `stock-tool` §18.12。

用法：`backend\\.venv\\Scripts\\python.exe -X utf8 scripts\\dsh_schedule_sync_check.py`
退出码：0 = 两判据全过；1 = 有不一致（明细见输出）。
"""
import hashlib
import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")

REPO = r"G:\workagent1\stock-tool\knowledge\schedule.md"
VAULT = r"G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge\schedule.md"

from app.collectors import jobs  # noqa: E402

rc = 0

print("=== A. 代码镜像一致（_DUE_ITEMS vs 权威源 schedule.md）===")
sched = jobs._parse_schedule_delayed()
print("  解析到 %d 行（权威源）/ 代码 _DUE_ITEMS %d 项" % (len(sched), len(jobs._DUE_ITEMS)))
issues = jobs.check_due_items_sync()
if issues:
    rc = 1
    for i in issues:
        print("  ❌", i)
else:
    print("  ✅ 0 issue —— 逐项一致")


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


print()
print("=== B. 两份 schedule.md 逐字一致（SHA256）===")
try:
    h1, h2 = _sha(REPO), _sha(VAULT)
    size = len(open(REPO, "rb").read())
except OSError as exc:
    rc = 1
    print("  ❌ 读取失败：%s" % exc)
else:
    print("  repo  %s" % h1)
    print("  vault %s" % h2)
    if h1 == h2:
        print("  ✅ 相同（%d B）" % size)
    else:
        rc = 1
        print("  ❌ 不同 ⇒ 跑 scripts\\sync_knowledge_mirror.py（根层单向 仓库→Vault）同步")

print()
print("=== 结论：%s ===" % ("PASS（A+B 全过）" if rc == 0 else "FAIL（见上）"))
raise SystemExit(rc)
