"""迁移：valuation_daily 加 `source` 溯源列（L3）。

派单：`20260916-1155-dsh-claude-valuation-fix-enable.md` ① ③。

背景：估值采集口径于 2026-08-15 断点从「百度逐股」切到「Tushare daily_basic 全市场」，
需要一列记录每行来自哪个口径，供下游（选股/进化样本）隔离污染期数据。

设计要点：
- **幂等**：列已存在即跳过（可反复执行）。
- **前置备份**：调 `app.services.backup_service.backup_now()` 留一份（SQLite 在线备份，处理 WAL）。
- **不重写表**：SQLite `ADD COLUMN` 是元数据级操作，7.67M 行表秒级完成、不膨胀文件。
- **自校验**：加列后 `PRAGMA table_info` 断言该列存在，否则非 0 退出。
- **历史行留 NULL**（不追溯回填）：断点前的百度历史行 source 保持 NULL。

用法（在 backend 目录下，用项目 venv）：
    .venv/Scripts/python.exe scripts/migrate_valuation_source_20260916.py
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import DATA_DIR  # noqa: E402

DB_PATH = DATA_DIR / "stock_tool.db"
TABLE = "valuation_daily"
COLUMN = "source"
COLUMN_DDL = "TEXT"


def _column_exists(con: sqlite3.Connection) -> bool:
    return any(r[1] == COLUMN for r in con.execute(f"PRAGMA table_info({TABLE})"))


def _row_count(con: sqlite3.Connection) -> int:
    return con.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]


def main() -> int:
    if not DB_PATH.exists():
        print(f"[FAIL] 数据库不存在：{DB_PATH}")
        return 1

    # ---- 前置备份（派单 ③ 硬要求）----
    from app.services.backup_service import backup_now

    info = backup_now()
    print(f"[备份] {info['path']}（{info['size_mb']} MB，保留 {info['kept']} 份）")
    if not info["path"]:
        print("[FAIL] 备份未产生，拒绝改结构")
        return 1

    con = sqlite3.connect(str(DB_PATH))
    try:
        before = _row_count(con)
        if _column_exists(con):
            print(f"[跳过] {TABLE}.{COLUMN} 已存在（幂等），行数 {before:,}")
            return 0

        con.execute(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} {COLUMN_DDL}")
        con.commit()

        # ---- 自校验：加列后断言存在，且行数未变（ADD COLUMN 不重写表）----
        assert _column_exists(con), f"[FAIL] 加列后 PRAGMA 仍无 {COLUMN}"
        after = _row_count(con)
        assert after == before, f"[FAIL] 行数变化 {before} → {after}（ADD COLUMN 不应改行数）"

        cols = [(r[1], r[2]) for r in con.execute(f"PRAGMA table_info({TABLE})")]
        print(f"[OK] 已加列 {TABLE}.{COLUMN} {COLUMN_DDL}")
        print(f"[OK] 列清单：{cols}")
        print(f"[OK] 行数不变：{before:,}（历史行 {COLUMN}=NULL）")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
