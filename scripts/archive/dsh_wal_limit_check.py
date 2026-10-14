# -*- coding: utf-8 -*-
"""WAL 根治验证（2026-09-11 DSH 立）—— 两件事：①连接层是否真下发 journal_size_limit ②机制实证

机制：SQLite 的 `journal_size_limit` 默认 -1（不限制）→ checkpoint 只把 WAL **复位复用**，
**从不收缩文件**；设了上限后，每次 checkpoint 会把 -wal 截断到 ≤ 该值。
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'✅' if cond else '❌'} {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def mb(p: str) -> float:
    return round(os.path.getsize(p) / 1024 / 1024, 1) if os.path.exists(p) else 0.0


def main() -> int:
    print("[1] 连接层：app 引擎的每个连接是否都下发了 journal_size_limit")
    from app.core.database import WAL_SIZE_LIMIT, engine
    with engine.connect() as conn:
        got = conn.exec_driver_sql("PRAGMA journal_size_limit").scalar()
        jm = conn.exec_driver_sql("PRAGMA journal_mode").scalar()
        fk = conn.exec_driver_sql("PRAGMA foreign_keys").scalar()
        bt = conn.exec_driver_sql("PRAGMA busy_timeout").scalar()
    check("journal_size_limit 已下发", got == WAL_SIZE_LIMIT, f"实得 {got} / 期望 {WAL_SIZE_LIMIT}")
    check("journal_mode=wal", str(jm).lower() == "wal", str(jm))
    check("foreign_keys 仍开启", fk == 1, str(fk))
    check("busy_timeout 仍为 5000", bt == 5000, str(bt))

    print("\n[2] 机制实证：不设上限时 checkpoint 不收缩 / 设了上限才收缩")
    demo = os.path.join(tempfile.gettempdir(), "wal_limit_demo.db")
    for suf in ("", "-wal", "-shm"):
        try:
            os.remove(demo + suf)
        except OSError:
            pass
    con = sqlite3.connect(demo)
    con.execute("PRAGMA journal_mode=WAL")
    # 关闭自动 checkpoint，复现"WAL 自由增长"那段历史（生产库 928MB 就是这么来的：
    # 某段时间没能 checkpoint → 高水位被顶上去 → 之后不设上限就永不回落）
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, blob BLOB)")
    con.commit()
    chunk = b"x" * 1_000_000  # 1MB
    for i in range(40):       # ~40MB 写入 → WAL 长到几十 MB
        con.execute("INSERT INTO t (blob) VALUES (?)", (chunk,))
        con.commit()
    before = mb(demo + "-wal")
    con.execute("PRAGMA wal_checkpoint(PASSIVE)")
    after_default = mb(demo + "-wal")
    check(
        f"默认(limit=-1)：WAL 长到 {before}MB 后 checkpoint 仍不收缩 [{before}MB → {after_default}MB]",
        after_default > 20,
        "若这里变小，说明本机默认行为与预期不同，需复核",
    )
    # 设上限：**新连接**（无残留读快照，checkpoint 能完整 reset）→ 应被截断到 ≤ limit
    con.close()
    con2 = sqlite3.connect(demo)
    con2.execute("PRAGMA journal_size_limit=%d" % (8 * 1024 * 1024))
    con2.execute("INSERT INTO t (blob) VALUES (?)", (chunk,))
    con2.commit()
    con2.execute("PRAGMA wal_checkpoint(PASSIVE)")
    after_limited = mb(demo + "-wal")
    check(
        f"设 limit=8MB（新连接，可完整 reset）：WAL 被截断到上限内 [{after_default}MB → {after_limited}MB]",
        after_limited <= 8.5,
        f"实得 {after_limited}MB",
    )
    con2.close()
    try:
        for suf in ("", "-wal", "-shm"):
            os.remove(demo + suf)
    except OSError:
        pass

    print("\n[3] 生产库当前状态")
    prod = r"G:\workagent1\stock-tool\data\stock_tool.db"
    check("当前 -wal 已很小", mb(prod + "-wal") < 64, f"{mb(prod + '-wal')}MB")

    print(f"\n{'=' * 46}")
    if FAILS:
        print(f"❌ 失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("✅ WAL 根治验证全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
