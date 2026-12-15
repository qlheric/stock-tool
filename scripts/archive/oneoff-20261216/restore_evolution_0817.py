# -*- coding: utf-8 -*-
"""恢复 2026-08-17 被 pytest 误删的 87 行 strategy_evolution（2026-09-11 DSH 立）

事故：`backend/tests/test_evolution_expectancy.py` 的 autouse teardown
`filter(trade_date == "2026-08-17").delete()` 跑在**生产库**上（config 默认 database_url 指生产库、
conftest 无隔离）→ 08-17 整批 87 行（rowid 11..97）消失。

来源备份：`G:\workagent1\stock-tool\backups\stock_tool_20260910_033000.db`
  （09-10 03:30 定时备份，含 08-17 的 87 行；**09-11 03:30 那份是删除之后取的，不含**，别用错）

用法：
    python scripts/restore_evolution_0817.py            # 干跑（只报告差异 + 抽样预览）
    python scripts/restore_evolution_0817.py --apply    # 执行（先自动做恢复前备份）
"""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

PROD = r"G:\workagent1\stock-tool\data\stock_tool.db"
SRC = r"G:\workagent1\stock-tool\backups\stock_tool_20260910_033000.db"
PRE_BACKUP = r"G:\workagent1\stock-tool\data\backups\stock_tool_pre_restore0817_20260911.db"
DATE = "2026-08-17"
TABLE = "strategy_evolution"


def _ro(path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.replace(chr(92), '/')}?mode=ro", uri=True)


def _cols(con: sqlite3.Connection) -> list[str]:
    return [r[1] for r in con.execute(f"PRAGMA table_info({TABLE})")]


def main() -> int:
    apply = "--apply" in sys.argv

    src = _ro(SRC)
    src_rows = src.execute(
        f"SELECT * FROM {TABLE} WHERE trade_date = ? ORDER BY id", (DATE,)
    ).fetchall()
    src_cols = _cols(src)
    print(f"[源] {SRC}")
    print(f"     08-17 行数 = {len(src_rows)}；表列数 = {len(src_cols)}")

    prod = sqlite3.connect(PROD)
    prod_cols = _cols(prod)
    print(f"[目标] {PROD}")
    print(f"     08-17 现有行数 = {prod.execute(f'SELECT COUNT(*) FROM {TABLE} WHERE trade_date = ?', (DATE,)).fetchone()[0]}"
          f"；总行数 = {prod.execute(f'SELECT COUNT(*) FROM {TABLE}').fetchone()[0]}")

    use_cols = [c for c in src_cols if c in prod_cols and c != "id"]
    dropped = [c for c in src_cols if c not in prod_cols]
    if dropped:
        print(f"     ⚠ 源有目标没有的列（将跳过）：{dropped}")
    print(f"     将按列写入：{use_cols}")

    if len(src_rows) != 87:
        print(f"🔴 源备份 08-17 行数为 {len(src_rows)}，不是预期的 87 —— 中止，请人工核对")
        return 2

    if not apply:
        print("\n[干跑] 抽样预览（前 3 行）:")
        idx = [src_cols.index(c) for c in use_cols]
        for r in src_rows[:3]:
            print("   ", {c: r[i] for c, i in zip(use_cols, idx)})
        print("\n→ 加 --apply 执行（会先自动做恢复前备份）")
        return 0

    # 恢复前备份（sqlite 在线备份，避免热库不一致）
    t0 = time.time()
    dst = sqlite3.connect(PRE_BACKUP)
    with dst:
        prod.backup(dst)
    dst.close()
    print(f"\n[恢复前备份] {PRE_BACKUP}（{time.time() - t0:.1f}s）")

    placeholders = ",".join("?" for _ in use_cols)
    collist = ",".join(use_cols)
    idx = [src_cols.index(c) for c in use_cols]
    payload = [tuple(r[i] for i in idx) for r in src_rows]
    with prod:
        prod.executemany(
            f"INSERT INTO {TABLE} ({collist}) VALUES ({placeholders})", payload
        )
    n = prod.execute(f"SELECT COUNT(*) FROM {TABLE} WHERE trade_date = ?", (DATE,)).fetchone()[0]
    tot = prod.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    print(f"[完成] 08-17 行数 = {n}；总行数 = {tot}（期望 87 / 1096）")
    prod.close()
    src.close()
    return 0 if (n == 87 and tot == 1096) else 3


if __name__ == "__main__":
    raise SystemExit(main())
