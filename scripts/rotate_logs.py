# -*- coding: utf-8 -*-
"""日志轮转与归档（2026-09-12 DSH 立 · 同日因误删改版）

背景：logs/watchdog.log 是「watchdog.cmd 把后端控制台 >> 重定向」+「watchdog.py 拉起记录」两路共写，
    历史零轮转 ⇒ 实测 53MB / 530,296 行；而 asus_watcher.py 有一条「全量扫 watchdog.log」路径会整读它。

**2026-09-12 血的教训（本文件初版）**：初版按「保留最新 21 个」直接 os.remove，
    结果删掉了知识库当证据引用的 data-20260828/0907/0911.log 与 calc-20260907/0911.log（5 个）。
    本版两条铁律：①**只归档不删除**（移到 logs/archive/，可回捞）；②**被知识库/记忆库引用过的文件名一律保护**。

规则：
  1) watchdog.log / data.log > 阈值 ⇒ 改名轮转（被占用则跳过，下次再试）
  2) 按日日志只**归档**到 logs/archive/，保留期 60 天（按 mtime）
  3) 归档前 grep `G:\\Obsidian\\AI_Project_Memory` 与 `stock-tool\\knowledge`，**文件名被引用 ⇒ 跳过并告警**
  4) 白名单 logs/PROTECTED_LOGS.txt（一行一条，支持正则）
"""
import datetime
import io
import os
import re
import shutil

LOGS = r"G:\workagent1\stock-tool\logs"
ARCH = os.path.join(LOGS, "archive")
PROTECT = os.path.join(LOGS, "PROTECTED_LOGS.txt")
REF_DIRS = [r"G:\Obsidian\AI_Project_Memory", r"G:\workagent1\stock-tool\knowledge"]
ROTATE_MB = 20
KEEP_DAYS = 60


def _load_protected():
    if not os.path.exists(PROTECT):
        return []
    out = []
    for ln in io.open(PROTECT, encoding="utf-8", errors="replace").read().splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            out.append(ln)
    return out


def _referenced(name):
    """在知识库/记忆库里 grep 文件名：被引用过就保护（防再犯的核心）。"""
    for d in REF_DIRS:
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            if "\\archive\\" in root + "\\" or "\\.git" in root:
                continue
            for fn in files:
                if not fn.lower().endswith((".md", ".txt", ".py")):
                    continue
                p = os.path.join(root, fn)
                try:
                    if name in io.open(p, encoding="utf-8", errors="replace").read():
                        return p
                except Exception:
                    pass
    return None


def _try_rotate(path, min_mb):
    if not os.path.exists(path):
        return None
    if os.path.getsize(path) < min_mb * 1024 * 1024:
        return None
    dst = path + "." + datetime.datetime.now().strftime("%Y%m%d-%H%M")
    try:
        os.rename(path, dst)
        return "轮转 -> %s (%.1f MB)" % (os.path.basename(dst), os.path.getsize(dst) / 1048576)
    except OSError as e:
        return "跳过（被占用：%s）" % type(e).__name__


def _archive_old():
    os.makedirs(ARCH, exist_ok=True)
    prot = _load_protected()
    cut = datetime.datetime.now() - datetime.timedelta(days=KEEP_DAYS)
    moved, protected, refused = [], [], []
    for fn in sorted(os.listdir(LOGS)):
        if not re.match(r"^(data|calc|sys)-\d{8}\.log$", fn):
            continue
        p = os.path.join(LOGS, fn)
        try:
            if datetime.datetime.fromtimestamp(os.path.getmtime(p)) > cut:
                continue
        except OSError:
            continue
        if any(re.fullmatch(r, fn) or r == fn for r in prot):
            protected.append(fn)
            continue
        ref = _referenced(fn)
        if ref:
            protected.append("%s(被 %s 引用)" % (fn, os.path.basename(ref)))
            continue
        try:
            shutil.move(p, os.path.join(ARCH, fn))
            moved.append(fn)
        except OSError:
            refused.append(fn)
    return moved, protected, refused


def main():
    out = []
    for nm, mb in (("watchdog.log", ROTATE_MB), ("data.log", 5)):
        r = _try_rotate(os.path.join(LOGS, nm), mb)
        if r:
            out.append("%s: %s" % (nm, r))
    moved, protected, refused = _archive_old()
    if moved:
        out.append("归档 %d 个（不删，在 archive/）: %s" % (len(moved), ", ".join(moved[:4])))
    if protected:
        out.append("受保护未动 %d 个: %s" % (len(protected), ", ".join(protected[:4])))
    if refused:
        out.append("跳过（占用）%d 个" % len(refused))
    print("[rotate_logs] %s" % (" ; ".join(out) if out else "无需动作"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
