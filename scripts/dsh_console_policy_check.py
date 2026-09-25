# -*- coding: utf-8 -*-
"""控制台静音闸自检（2026-09-14 DSH 立）—— `watchdog.log` 涨爆根因修复的回归检查。

背景（根因）：backend 由 `scripts/watchdog.py` 拉起，其 stdout/stderr 曾直挂
    `logs/watchdog.log` ⇒ ① app 日志「控制台 + 分类文件」双写，控制台那份纯重复；
    ② 第三方 akshare 的 tqdm 进度条逐帧写 `\r`（实测占该文件尾部 3000 行的 80%）。
    ⇒ 7 小时涨到 ≈60MB，且后端句柄常驻 ⇒ watchdog 每分钟 rename 轮转失败（WinError 32）。

修法：watchdog 拉起后端时置 `STOCKTOOL_CONSOLE=0` / `STOCKTOOL_TQDM=0`，
    并把 stdout/stderr 改挂 `logs/backend_console.log`（拉起前 >5MB 先轮转）。

本自检覆盖四项（用 backend venv 跑，退出码 0 = 全过）：
    A. STOCKTOOL_CONSOLE=0 → app logger 不挂 StreamHandler（分类文件 handler 仍在）
    B. STOCKTOOL_TQDM=0   → tqdm 默认 disable=True；**显式 disable=False 仍显示**（语义未改）
    C. 不设 env（默认）    → 控制台 handler 照旧存在（默认行为未改）
    D. watchdog._rotate_console_log：>5MB 才轮转、<5MB 不动、轮转后新文件可追加

用法：`backend\.venv\Scripts\python.exe -X utf8 scripts\dsh_console_policy_check.py`
"""
import importlib
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

results = []

# ---------- A / B：静音档 ----------
os.environ["STOCKTOOL_CONSOLE"] = "0"
os.environ["STOCKTOOL_TQDM"] = "0"
from app.core import logging as slog  # noqa: E402

lg = slog.get_logger("probe_quiet", "sys")
kinds = sorted(type(h).__name__ for h in lg.handlers)
results.append(("A handlers(quiet)", kinds))
assert "StreamHandler" not in kinds, "控制台 handler 未被静音"
assert "DayRotatingFileHandler" in kinds, "分类文件 handler 丢了"

import tqdm  # noqa: E402

bar = tqdm.tqdm(range(3), desc="probe")
results.append(("B tqdm default disable", bar.disable))
assert bar.disable is True, "tqdm 未静音"
bar2 = tqdm.tqdm(range(3), disable=False)
results.append(("B tqdm 显式 disable=False", bar2.disable))
assert bar2.disable is False, "显式 disable=False 被吞（语义被改）"

# ---------- C：默认档不受影响 ----------
os.environ["STOCKTOOL_CONSOLE"] = "1"
importlib.reload(slog)
lg2 = slog.get_logger("probe_default", "sys")
kinds2 = sorted(type(h).__name__ for h in lg2.handlers)
results.append(("C handlers(default)", kinds2))
assert "StreamHandler" in kinds2, "默认行为被改变（应仍挂控制台）"

# ---------- D：watchdog 侧控制台日志轮转 ----------
spec = importlib.util.spec_from_file_location(
    "wd_probe", str(ROOT / "scripts" / "watchdog.py"))
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)
wd._log = lambda m: results.append(("D watchdog-log", m))  # 不污染真 watchdog.log

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td) / "console_probe.log"
    wd.CONSOLE_LOG = tmp

    tmp.write_bytes(b"x" * (1024 * 1024))  # 1MB：不该轮转
    wd._rotate_console_log()
    assert tmp.exists() and not list(Path(td).glob("console_probe.log.*")), "1MB 就被轮转（阈值失效）"
    results.append(("D 1MB rotated?", False))

    tmp.write_bytes(b"x" * (6 * 1024 * 1024))  # 6MB：该轮转
    wd._rotate_console_log()
    rotated = list(Path(td).glob("console_probe.log.*"))
    results.append(("D 6MB rotated ->", [p.name for p in rotated]))
    assert rotated, "6MB 未轮转"
    assert not tmp.exists(), "轮转后原文件仍在（rename 语义不对）"

    tmp.write_bytes(b"new")  # 轮转后新文件应可被新后端接管
    results.append(("D 新文件可追加", tmp.read_bytes() == b"new"))

print("========== 控制台静音闸自检 ==========")
for k, v in results:
    print("%-26s %s" % (k, v))
print("ALL PASS（A/B/C/D 四项）")
