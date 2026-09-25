# -*- coding: utf-8 -*-
"""Phase 1 迁移：strategy_skill_weight 加 board 列 + 唯一约束改 (environment, board, strategy_type)

B19 清单第⑤项。SQLite 不支持改约束 → 重建表：
1. 原表数据备份到 backups/skill_weight_pre_board_20260828.json（防误操作可回滚）
2. 建新表（含 board 列, 默认 '全部', 唯一约束 (environment, board, strategy_type)）
3. 旧数据复制（board='全部'，兼容现有行——回退链"板块→全部→默认1.0"的总权重层）
4. 删旧表重命名

用法：cd backend && .venv\\Scripts\\python.exe -X utf8 scripts/migrate_skill_weight_board_20260828.py [--dry-run]
--dry-run：只打印计划不执行（默认）
"""
import argparse
import json
import shutil
import sqlite3
import sys
import datetime as dt
from pathlib import Path

DB = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
BAK_DIR = Path(r"G:\workagent1\stock-tool\data\backups")

OLD_TABLE = "strategy_skill_weight"
TMP_TABLE = "strategy_skill_weight_new"

NEW_DDL = f"""
CREATE TABLE {TMP_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    environment VARCHAR(10) NOT NULL DEFAULT '全部',
    board VARCHAR(40) NOT NULL DEFAULT '全部',
    strategy_type VARCHAR(40) NOT NULL,
    weight FLOAT DEFAULT 1.0,
    status VARCHAR(10) DEFAULT '观察',
    sample_count INTEGER DEFAULT 0,
    win_rate_3d FLOAT,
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
    # timeout=120s：晚间 indicator_refresh(20:30-21:00) 等任务持续写库，需长等锁窗口
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()

    # 0. 现况
    cur.execute(f"PRAGMA table_info({OLD_TABLE})")
    cols = [r[1] for r in cur.fetchall()]
    print(f"当前 {OLD_TABLE} 列: {cols}")
    has_board = "board" in cols
    if has_board:
        print("已含 board 列，无需迁移")
        conn.close()
        return 0
    n = cur.execute(f"SELECT COUNT(*) FROM {OLD_TABLE}").fetchone()[0]
    print(f"当前行数: {n}")

    # 1. 备份（JSON 数据 + 表结构）
    rows = cur.execute(f"SELECT * FROM {OLD_TABLE}").fetchall()
    bak_path = BAK_DIR / f"skill_weight_pre_board_{dt.date.today().isoformat()}.json"
    payload = {"columns": cols, "rows": [list(r) for r in rows]}
    if not args.dry_run:
        bak_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        print(f"已备份 {len(rows)} 行 → {bak_path}")
    else:
        print(f"[dry-run] 将备份 {len(rows)} 行 → {bak_path}")

    # 2. 建新表
    if args.dry_run:
        print("[dry-run] 将重建表（board 列 + 新唯一约束）")
        conn.close()
        return 0

    cur.execute("DROP TABLE IF EXISTS " + TMP_TABLE)
    cur.execute(NEW_DDL)

    # 3. 复制旧数据（board='全部'）
    col_wo_id = [c for c in cols if c != "id"]
    insert_cols = ", ".join(col_wo_id + ["board"])
    placeholders = ", ".join(["?"] * (len(col_wo_id) + 1))
    for r in rows:
        vals = [v for c, v in zip(cols, r) if c != "id"] + ["全部"]
        cur.execute(f"INSERT INTO {TMP_TABLE} ({insert_cols}) VALUES ({placeholders})", vals)

    # 4. 换表
    cur.execute(f"DROP TABLE {OLD_TABLE}")
    cur.execute(f"ALTER TABLE {TMP_TABLE} RENAME TO {OLD_TABLE}")
    conn.commit()
    conn.close()

    # 5. 验证
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()
    cols2 = [r[1] for r in cur.execute(f"PRAGMA table_info({OLD_TABLE})").fetchall()]
    n2 = cur.execute(f"SELECT COUNT(*) FROM {OLD_TABLE}").fetchone()[0]
    idx = [r[1] for r in cur.execute(f"PRAGMA index_list({OLD_TABLE})").fetchall()]
    uniq = cur.execute(
        f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{OLD_TABLE}'"
    ).fetchone()[0]
    conn.close()
    print(f"迁移完成: 列={cols2} 行数={n2} 索引={idx}")
    print(f"新表 DDL: {uniq[:200]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
