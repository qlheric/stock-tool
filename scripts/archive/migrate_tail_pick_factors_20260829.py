# -*- coding: utf-8 -*-
"""D6① 迁移：tail_pick 加 factors 列（尾盘宝能力维度独立进化数据链）。

简单加列（不改唯一约束、不重建表）：备份现有行 → ALTER TABLE ADD COLUMN → 验证。
运行：backend/.venv/Scripts/python.exe -X utf8 scripts/migrate_tail_pick_factors_20260829.py
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

DB = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
BAK_DIR = Path(r"G:\workagent1\stock-tool\data\backups")
TABLE = "tail_pick"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=False)
    args = ap.parse_args()
    if not DB.exists():
        print(f"DB 不存在: {DB}")
        return 1
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()
    cols = [r[1] for r in cur.execute(f"PRAGMA table_info({TABLE})").fetchall()]
    print(f"当前 {TABLE} 列: {cols}")
    if "factors" in cols:
        print("已含 factors 列，无需迁移")
        conn.close()
        return 0
    n = cur.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    rows = cur.execute(f"SELECT * FROM {TABLE}").fetchall()
    bak_path = BAK_DIR / f"tail_pick_pre_factors_{dt.date.today().isoformat()}.json"
    if args.dry_run:
        print(f"[dry-run] 将加 factors 列，备份 {n} 行 → {bak_path}")
        conn.close()
        return 0
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    bak_path.write_text(
        json.dumps({"columns": cols, "rows": [list(r) for r in rows]}, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    print(f"已备份 {n} 行 → {bak_path}")
    cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN factors TEXT DEFAULT '{{}}'")
    conn.commit()
    cols2 = [r[1] for r in cur.execute(f"PRAGMA table_info({TABLE})").fetchall()]
    n2 = cur.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    conn.close()
    print(f"迁移完成: 列={cols2} 行数={n2}")
    assert "factors" in cols2, "factors 列未添加成功"
    return 0


if __name__ == "__main__":
    sys.exit(main())
