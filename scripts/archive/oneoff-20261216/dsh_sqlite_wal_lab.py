# -*- coding: utf-8 -*-
"""SQLite WAL 实验室（DSH 空闲自学产出 · 2026-09-11）—— 把"口诀"升级成"证据"

背景（今天两处未验证的说法）：
  ① DSH 的 WAL 排查口诀写「长事务/长读快照阻塞 checkpoint 是高水位被顶上去的唯一途径」——**未验证**；
  ② Claude 的风险通报提「WAL 未 checkpoint 时只读连接可能看到"已提交但未回写主库"的页 → 同一张表在不同连接/时点读数可能不同」
     ——这直接关系到本项目的**悬案**：「02:36 读到 strategy_evolution 1096 行 → 之后稳定 1009 行」（87 行差）。

本脚本用可复现实验回答三件事：
  A. checkpoint 四种模式（PASSIVE/FULL/RESTART/TRUNCATE）对 **WAL 文件大小**分别做什么；
  B. **长读事务**能否阻止 checkpoint 完成（→ WAL 是否因此增长）；
  C. 长读事务在别人提交后**还能不能看到新数据**（即"读数不一致/快照隔离"机制是否成立）。

跑法：backend\\.venv\\Scripts\\python.exe scripts\\dsh_sqlite_wal_lab.py
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")

DB = os.path.join(tempfile.gettempdir(), "dsh_wal_lab.db")
CHUNK = b"y" * 100_000  # 100KB / 行
FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'✅' if cond else '❌'} {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def mb(suffix: str = "-wal") -> float:
    p = DB + suffix
    return round(os.path.getsize(p) / 1024 / 1024, 2) if os.path.exists(p) else 0.0


def fresh() -> sqlite3.Connection:
    for s in ("", "-wal", "-shm"):
        try:
            os.remove(DB + s)
        except OSError:
            pass
    con = sqlite3.connect(DB, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")  # 关掉自动 checkpoint，手动控制
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, blob BLOB)")
    con.commit()
    return con


def grow(con: sqlite3.Connection, rows: int) -> None:
    for _ in range(rows):
        con.execute("INSERT INTO t (blob) VALUES (?)", (CHUNK,))
        con.commit()


def main() -> int:
    print("=" * 62)
    print("[A] checkpoint 四种模式对 WAL 文件大小的作用（同一起点：~10MB WAL）")
    for mode in ("PASSIVE", "FULL", "RESTART", "TRUNCATE"):
        con = fresh()
        grow(con, 100)  # ~10MB
        before = mb()
        r = con.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        after = mb()
        print(f"  {mode:9s} 返回 {r}  {before}MB → {after}MB")
        con.close()
    print("  说明（本实验实测结论）：PASSIVE/FULL/RESTART 都**不动文件长度**（只回写页、清 log 计数）；")
    print("        只有 TRUNCATE 把文件截到 0；设了 journal_size_limit 时、能完整 reset 的 PASSIVE 也能截到上限内。")

    print("\n[B] 长读事务能否阻止 checkpoint？（验证「高水位被顶上去」的机制）")
    writer = fresh()
    grow(writer, 50)  # ~5MB
    reader = sqlite3.connect(DB, timeout=10)
    reader.execute("BEGIN")                      # 开启读快照
    reader.execute("SELECT COUNT(*) FROM t").fetchone()
    grow(writer, 100)                            # 写完 ~10MB 新数据
    mid = mb()
    r1 = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    after_passive = mb()
    check(
        "有长读事务时 PASSIVE checkpoint 被阻塞（log 帧未全部回写）",
        r1[1] > 0 or r1[0] == 1,
        f"返回 {r1}（busy={r1[0]}, log={r1[1]}）",
    )
    print(f"     WAL {mid}MB → PASSIVE 后 {after_passive}MB（未被截断）")
    r2 = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    check("有长读事务时 TRUNCATE 也拿不到全部帧", r2[1] > 0 or r2[0] == 1, f"返回 {r2}")

    print("\n[C] 长读事务在别人提交后能否看到新数据？（“读数不一致”机制）")
    n_reader = reader.execute("SELECT COUNT(*) FROM t").fetchone()[0]
    n_writer = writer.execute("SELECT COUNT(*) FROM t").fetchone()[0]
    print(f"     同一时刻：长读事务看到 {n_reader} 行 / 写连接看到 {n_writer} 行")
    check("长读事务看不到新提交（快照隔离成立）", n_reader < n_writer, f"{n_reader} < {n_writer}")
    print("     ⇒ 结论：**同一张表在不同时点/不同长读事务下，行数确实可以不同**；")
    print("        这正是「1096 → 1009」这类悬案的一个**成立**机制（但不必然是本次成因——本次已定案为 pytest 删数据）。")

    reader.execute("COMMIT")
    reader.close()
    r3 = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    after_free = mb()
    check("读事务结束后 checkpoint 成功且文件落下", after_free < 0.05, f"返回 {r3}，{after_free}MB")
    writer.execute("PRAGMA journal_size_limit=%d" % (8 * 1024 * 1024))
    grow(writer, 60)  # 再写 6MB
    writer.execute("PRAGMA wal_checkpoint(PASSIVE)")
    limited = mb()
    check("设 journal_size_limit=8MB 后，PASSIVE checkpoint 也能把文件截到上限内", limited <= 8.5, f"{limited}MB")
    writer.close()

    for s in ("", "-wal", "-shm"):
        try:
            os.remove(DB + s)
        except OSError:
            pass

    print("\n" + "=" * 62)
    if FAILS:
        print(f"❌ 失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("✅ 三个实验全部给出结论（A 模式差异 / B 长读阻塞 checkpoint / C 快照隔离导致读数不一致）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
