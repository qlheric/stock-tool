# -*- coding: utf-8 -*-
"""检查 mnemon.db 内容"""
import os
import sqlite3

conn = sqlite3.connect(os.path.expanduser(r"~\.mnemon\data\default\mnemon.db"))
cur = conn.cursor()
tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print("表:", tables)
for t in tables:
    try:
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t}: {n} 行")
        if n and t in ("insights", "memories", "items", "facts"):
            for r in cur.execute(f"SELECT * FROM {t} LIMIT 2").fetchall():
                print("   ", str(r)[:150])
    except Exception as e:
        print(f"  {t}: ERR {e}")
conn.close()
