# -*- coding: utf-8 -*-
"""生产库 WAL 收缩（幂等）—— 2026-09-11 DSH 立

背景：`stock_tool.db-wal` 涨到 **928MB**（主库 2434MB）。实测 `wal_checkpoint(TRUNCATE)` 返回 `(0,0,0)`，
说明**页其实早已全部回写主库**，928MB 只是 SQLite **不自动收缩文件**留下的空洞 →
不用恐慌数据不一致，但白占近 1GB 磁盘，且 WAL 会随写入继续长。

做法：`PRAGMA wal_checkpoint(TRUNCATE)`（把 WAL 截断到 0）+ `quick_check` 复核。
用法：python scripts/wal_checkpoint.py        （可在写库窗口外由定时任务调用）
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
sys.stdout.reconfigure(encoding="utf-8")


def _mb(p: str) -> float:
    return round(os.path.getsize(p) / 1024 / 1024, 1) if os.path.exists(p) else 0.0


def main() -> int:
    wal = DB + "-wal"
    before = _mb(wal)
    print(f"[前] wal={before}MB  main={_mb(DB)}MB")
    if before < 1:
        print("WAL 已很小，无事可做")
        return 0
    t0 = time.time()
    con = sqlite3.connect(DB, timeout=60)
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    r = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    ok = con.execute("PRAGMA quick_check").fetchone()[0]
    con.close()
    after = _mb(wal)
    print(f"[后] wal={after}MB  用时 {round(time.time() - t0, 1)}s  journal_mode={mode}")
    print(f"     checkpoint 返回 {r}（busy, log, checkpointed）；quick_check={ok}")
    print(f"     {'✅ 收缩成功' if after < before else '⚠ 未收缩（可能有长事务占用，稍后重试）'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
