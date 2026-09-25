# -*- coding: utf-8 -*-
"""replay 表补分账字段迁移（派单 20260910-2315）：replay_batch + factor_snapshot。

create_all 补不了已存在表的列，故 ALTER TABLE 先行。
用法（只在隔离测试库跑，绝不指向生产库）：
    DATABASE_URL=sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db \
    .venv/Scripts/python.exe scripts/migrate_replay_20260910.py
"""
from sqlalchemy import text

from app.core.database import engine

# 新增列名 -> DDL（幂等：已存在则跳过）
NEW_COLS = [
    ("replay_batch", "VARCHAR(20) DEFAULT ''"),
    ("factor_snapshot", "TEXT DEFAULT '{}'"),
]


def main() -> None:
    with engine.begin() as conn:
        existing = {r[1] for r in conn.execute(text("PRAGMA table_info(strategy_evolution_replay)"))}
        for name, ddl in NEW_COLS:
            if name in existing:
                print(f"跳过 {name}（已存在）")
                continue
            conn.execute(text(f"ALTER TABLE strategy_evolution_replay ADD COLUMN {name} {ddl}"))
            print(f"已加列 {name}")
    print("迁移完成")


if __name__ == "__main__":
    main()
