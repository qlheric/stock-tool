# -*- coding: utf-8 -*-
"""用临时 SQLite 验证 skill_weight 迁移重建逻辑（不碰真实库）"""
import sqlite3
import tempfile
import os

OLD = "strategy_skill_weight"
NEW = "strategy_skill_weight_new"
OLD_DDL = """
CREATE TABLE strategy_skill_weight (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    environment VARCHAR(10) NOT NULL DEFAULT '全部',
    strategy_type VARCHAR(40) NOT NULL,
    weight FLOAT DEFAULT 1.0,
    status VARCHAR(10) DEFAULT '观察',
    sample_count INTEGER DEFAULT 0,
    win_rate_3d FLOAT,
    updated_round INTEGER DEFAULT 0,
    last_updated VARCHAR(19) DEFAULT '',
    UNIQUE (environment, strategy_type)
)
"""
NEW_DDL = f"""
CREATE TABLE {NEW} (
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

path = os.path.join(tempfile.gettempdir(), "mig_test.db")
if os.path.exists(path):
    os.remove(path)
conn = sqlite3.connect(path)
cur = conn.cursor()
cur.execute(OLD_DDL)
cur.executemany(
    "INSERT INTO strategy_skill_weight (environment, strategy_type, weight, status, sample_count, updated_round) VALUES (?,?,?,?,?,?)",
    [
        ("牛", "morning", 1.3, "强化", 25, 2),
        ("震荡", "tail", 1.0, "稳定", 33, 2),
        ("牛", "morning_dim:高开1-5%", 1.0, "稳定", 20, 2),
    ],
)
conn.commit()
cur.execute("PRAGMA table_info(strategy_skill_weight)")
cols = [r[1] for r in cur.fetchall()]
rows = cur.execute("SELECT * FROM strategy_skill_weight").fetchall()
col_wo_id = [c for c in cols if c != "id"]
insert_cols = ", ".join(col_wo_id + ["board"])
placeholders = ", ".join(["?"] * (len(col_wo_id) + 1))

cur.execute("DROP TABLE IF EXISTS " + NEW)
cur.execute(NEW_DDL)
for r in rows:
    vals = [v for c, v in zip(cols, r) if c != "id"] + ["全部"]
    cur.execute(f"INSERT INTO {NEW} ({insert_cols}) VALUES ({placeholders})", vals)
cur.execute(f"DROP TABLE {OLD}")
cur.execute(f"ALTER TABLE {NEW} RENAME TO {OLD}")
conn.commit()

cur.execute("PRAGMA table_info(strategy_skill_weight)")
cols2 = [r[1] for r in cur.fetchall()]
n2 = cur.execute("SELECT COUNT(*) FROM strategy_skill_weight").fetchone()[0]
sample = cur.execute("SELECT environment, board, strategy_type, weight FROM strategy_skill_weight LIMIT 3").fetchall()
ddl = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='strategy_skill_weight'").fetchone()[0]
conn.close()
print("测试结果:")
print("  列:", cols2)
print("  行数:", n2, "(期望 3)")
print("  样例:", sample)
print("  UNIQUE 约束含 (environment,board,strategy_type):", "UNIQUE (environment, board, strategy_type)" in ddl)
print("  'board' in 唯一约束:", "board" in ddl.split("UNIQUE")[1])
os.remove(path)
