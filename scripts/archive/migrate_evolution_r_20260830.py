# -*- coding: utf-8 -*-
"""D8⑤ 迁移：strategy_evolution 加 R-multiple 评估列
（entry_price/stop_price/risk_pct/r_1d）。简单加列，备份后 ALTER。"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

DB = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
BAK_DIR = Path(r"G:\workagent1\stock-tool\data\backups")
TABLE = "strategy_evolution"
NEW_COLS = ["entry_price", "stop_price", "risk_pct", "r_1d"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=False)
    args = ap.parse_args()
    conn = sqlite3.connect(DB, timeout=120)
    cur = conn.cursor()
    cols = [r[1] for r in cur.execute(f"PRAGMA table_info({TABLE})").fetchall()]
    print(f"当前列: {cols}")
    missing = [c for c in NEW_COLS if c not in cols]
    if not missing:
        print("已含全部 R 列，无需迁移")
        conn.close()
        return 0
    n = cur.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    if args.dry_run:
        print(f"[dry-run] 将加列 {missing}（{n} 行不动）")
        conn.close()
        return 0
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    rows = cur.execute(f"SELECT * FROM {TABLE}").fetchall()
    bak = BAK_DIR / f"strategy_evolution_pre_r_{dt.date.today().isoformat()}.json"
    bak.write_text(json.dumps({"columns": cols, "rows": [list(r) for r in rows]}, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"已备份 {n} 行 → {bak}")
    for c in missing:
        cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN {c} FLOAT")
    conn.commit()
    cols2 = [r[1] for r in cur.execute(f"PRAGMA table_info({TABLE})").fetchall()]
    conn.close()
    print(f"迁移完成: {cols2}")
    assert all(c in cols2 for c in NEW_COLS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
