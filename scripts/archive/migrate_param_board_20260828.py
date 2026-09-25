# -*- coding: utf-8 -*-
"""Phase 4 迁移：strategy_parameter 加 board 列 + 唯一约束改 (environment, board, strategy_type)

同 strategy_skill_weight 迁移模式：备份 → 重建表 → 旧数据 board='全部' → 换表验证。
"""
import argparse
import json
import sqlite3
import sys
import datetime as dt
from pathlib import Path

DB = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
BAK_DIR = Path(r"G:\workagent1\stock-tool\data\backups")
OLD_TABLE = "strategy_parameter"
TMP_TABLE = "strategy_parameter_new"
NEW_DDL = f"""
CREATE TABLE {TMP_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    environment VARCHAR(10) NOT NULL DEFAULT '全部',
    board VARCHAR(40) NOT NULL DEFAULT '全部',
    strategy_type VARCHAR(40) NOT NULL,
    params TEXT DEFAULT '{{}}',
    default_params TEXT DEFAULT '{{}}',
    sample_count INTEGER DEFAULT 0,
    win_rate_3d FLOAT,
    hit_rate_3d FLOAT,
    avg_3d FLOAT,
    updated_round INTEGER DEFAULT 0,
    last_updated VARCHAR(19) DEFAULT '',
    UNIQUE (environment, board, strategy_type)
)
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=False)
    args = ap.parse_args()
    if not DB.exists():
        print(f"DB 不存在: {DB}")
        return 1
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({OLD_TABLE})")
    cols = [r[1] for r in cur.fetchall()]
    print(f"当前 {OLD_TABLE} 列: {cols}")
    if "board" in cols:
        print("已含 board 列，无需迁移")
        conn.close()
        return 0
    n = cur.execute(f"SELECT COUNT(*) FROM {OLD_TABLE}").fetchone()[0]
    print(f"当前行数: {n}")
    rows = cur.execute(f"SELECT * FROM {OLD_TABLE}").fetchall()
    bak_path = BAK_DIR / f"param_pre_board_{dt.date.today().isoformat()}.json"
    if not args.dry_run:
        bak_path.write_text(json.dumps({"columns": cols, "rows": [list(r) for r in rows]}, ensure_ascii=False), encoding="utf-8")
        print(f"已备份 {len(rows)} 行 → {bak_path}")
    else:
        print(f"[dry-run] 将备份 {len(rows)} 行 → {bak_path}")
        conn.close()
        return 0
    cur.execute("DROP TABLE IF EXISTS " + TMP_TABLE)
    cur.execute(NEW_DDL)
    col_wo_id = [c for c in cols if c != "id"]
    insert_cols = ", ".join(col_wo_id + ["board"])
    placeholders = ", ".join(["?"] * (len(col_wo_id) + 1))
    for r in rows:
        vals = [v for c, v in zip(cols, r) if c != "id"] + ["全部"]
        cur.execute(f"INSERT INTO {TMP_TABLE} ({insert_cols}) VALUES ({placeholders})", vals)
    cur.execute(f"DROP TABLE {OLD_TABLE}")
    cur.execute(f"ALTER TABLE {TMP_TABLE} RENAME TO {OLD_TABLE}")
    conn.commit()
    conn.close()
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()
    cols2 = [r[1] for r in cur.execute(f"PRAGMA table_info({OLD_TABLE})").fetchall()]
    n2 = cur.execute(f"SELECT COUNT(*) FROM {OLD_TABLE}").fetchone()[0]
    ddl = cur.execute(f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{OLD_TABLE}'").fetchone()[0]
    conn.close()
    print(f"迁移完成: 列={cols2} 行数={n2}")
    print("UNIQUE 含 board:", "board" in ddl.split("UNIQUE")[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
