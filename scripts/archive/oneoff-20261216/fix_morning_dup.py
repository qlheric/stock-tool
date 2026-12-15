# -*- coding: utf-8 -*-
"""清理早盘宝当日重复行（保留锁定批）—— 2026-09-11 DSH 立

事故：早盘宝 `run_morning_screen` 的锁定是**流程末尾**才落盘（`_save_locked_result`），
第一次生成期间（09:32:49 落库 → 09:33:14 锁定，约 25s 窗口）第二次调用查不到锁定结果
→ 重新选股（结果不同）→ 又写 3 只 ⇒ 当日 6 行、`/morning/day.picked=6`，
而列表取 `/morning/screen`（锁定批 3 只）⇒ **页面"入选 6 只"但只列 3 只**。

本脚本：以**锁定结果**为准，删除当日不在锁定批里的行（幂等：已清理则不做任何事）。
用法：
    python scripts/fix_morning_dup.py 2026-09-11           # 干跑
    python scripts/fix_morning_dup.py 2026-09-11 --apply   # 执行（先自动做恢复前备份）
"""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
sys.stdout.reconfigure(encoding="utf-8")

PROD = r"G:\workagent1\stock-tool\data\stock_tool.db"
PRE_BACKUP = r"G:\workagent1\stock-tool\data\backups\stock_tool_pre_morning_dedup_20260911.db"


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    apply = "--apply" in sys.argv
    day = args[0] if args else "2026-09-11"

    # 1) 取锁定批（权威口径：与 /morning/screen 同一来源）
    from app.services.morning_service import _load_locked_result

    locked = _load_locked_result(day)
    if not locked:
        print(f"🔴 未找到 {day} 的锁定结果 → 中止（宁可不清理，也不误删）")
        return 2
    keep = {r["ts_code"] for r in (locked.get("results") or [])}
    print(f"[锁定批] {day} 共 {len(keep)} 只：{sorted(keep)}")

    # 2) 比对库内当日行
    con = sqlite3.connect(PROD)
    rows = con.execute(
        "SELECT id, ts_code, name FROM morning_pick WHERE pick_date = ? ORDER BY id", (day,)
    ).fetchall()
    print(f"[库内] {day} 共 {len(rows)} 行")
    stale = [r for r in rows if r[1] not in keep]
    for r in rows:
        print(f"   id={r[0]:5d} {r[1]} {r[2]:8s} {'保留（锁定批）' if r[1] in keep else '🔴 陈旧（将删）'}")
    if not stale:
        print("\n✅ 无重复行，无需清理")
        con.close()
        return 0
    print(f"\n将删除 {len(stale)} 行：{[r[1] for r in stale]}")

    if not apply:
        print("→ 加 --apply 执行（会先自动做恢复前备份）")
        con.close()
        return 0

    # 3) 恢复前备份 + 删除 + 复核
    t0 = time.time()
    dst = sqlite3.connect(PRE_BACKUP)
    with dst:
        con.backup(dst)
    dst.close()
    print(f"[恢复前备份] {PRE_BACKUP}（{time.time() - t0:.1f}s）")

    with con:
        con.executemany("DELETE FROM morning_pick WHERE id = ?", [(r[0],) for r in stale])
    left = con.execute(
        "SELECT COUNT(*) FROM morning_pick WHERE pick_date = ?", (day,)
    ).fetchone()[0]
    left_codes = [r[0] for r in con.execute(
        "SELECT ts_code FROM morning_pick WHERE pick_date = ? ORDER BY id", (day,)
    ).fetchall()]
    con.close()
    print(f"[完成] {day} 剩余 {left} 行：{left_codes}")
    ok = left == len(keep) and set(left_codes) == keep
    print("✅ 与锁定批一致" if ok else "🔴 与锁定批不一致，请人工核对")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
