# -*- coding: utf-8 -*-
"""启动补列自愈闸门 · 改前/改后对照探针（2026-09-12 派单 20260912-1235）

三跑制（每跑一条可复跑命令，产物 = JSON 快照 + 断言）：
  1) setup : 只读导出**真实测试库** `data/stock_tool_test.db` 的 schema 到影子库，
             并人为 DROP COLUMN 造成「模型有、库没有」场景；落 dump_aligned / dump_broken
  2) gate  : 调 `app.core.schema_selfheal.selfheal_columns()`（= main.py 启动时同一函数），
             落 dump_after，断言：
                - SCHEMA_SELFHEAL=off（默认）→ 一列不动
                - SCHEMA_SELFHEAL=on        → 缺列补回、**既有列一列不丢/类型默认值不变**
用法：
  python scripts/claude_schema_selfheal_probe_20260912.py setup <影子库路径> <快照前缀>
  SCHEMA_SELFHEAL=on  python scripts/claude_schema_selfheal_probe_20260912.py gate <影子库路径> <快照前缀>
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

SRC_TEST_DB = r"G:\workagent1\stock-tool\data\stock_tool_test.db"
# 候选破坏列（脚本 docstring 记载过「曾缺」的列，均非主键/索引列）
CANDIDATES = [
    ("strategy_evolution_replay", "replay_batch"),
    ("strategy_evolution_replay", "factor_snapshot"),
    ("emotion_daily", "prev_limit_down_avg_pct"),
    ("morning_pick", "entry_price"),
]


def _dump(db: str) -> dict:
    """全库列快照：{表: [[列名, 类型, notnull, 默认值, pk], ...]}（排序稳定，便于逐位比对）。"""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]
    out = {}
    for t in tables:
        out[t] = [[c[1], c[2], c[3], c[4], c[5]] for c in con.execute(f'PRAGMA table_info("{t}")')]
    con.close()
    return out


def _save(path: str, data: dict) -> None:
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _cols(dump: dict, t: str) -> list[str]:
    return [c[0] for c in dump.get(t, [])]


def _build_shadow(dst_db: str) -> int:
    """只读导出真实测试库 schema（不含数据）→ 影子库，保证场景基于真实表结构。"""
    src = sqlite3.connect(f"file:{SRC_TEST_DB}?mode=ro", uri=True)
    rows = src.execute(
        "select type, name, sql from sqlite_master where sql is not null "
        "and name not like 'sqlite_%' "
        "order by case type when 'table' then 1 when 'index' then 2 when 'trigger' then 3 else 4 end"
    ).fetchall()
    src.close()
    Path(dst_db).unlink(missing_ok=True)
    dst = sqlite3.connect(dst_db)
    dst.execute("PRAGMA foreign_keys=OFF")
    n = 0
    for _type, _name, sql in rows:
        try:
            dst.execute(sql)
            n += 1
        except sqlite3.Error as exc:  # 自动索引等无 SQL 的对象会跳过
            print(f"  [跳过建对象] {exc}")
    dst.commit()
    return n


def cmd_setup(dst_db: str, prefix: str) -> int:
    print(f"[1] 影子库（真实测试库 schema，只读导出）: {SRC_TEST_DB}\n    → {dst_db}")
    print(f"    建对象 {_build_shadow(dst_db)} 个")
    aligned = _dump(dst_db)
    _save(f"{prefix}_aligned.json", aligned)
    print(f"[2] 基准快照：{len(aligned)} 张表 / {sum(len(v) for v in aligned.values())} 列 → {prefix}_aligned.json")

    con = sqlite3.connect(dst_db)
    dropped = []
    for t, c in CANDIDATES:
        if len(dropped) >= 2:
            break
        try:
            con.execute(f'ALTER TABLE "{t}" DROP COLUMN "{c}"')
            dropped.append((t, c))
            print(f"    [人为破坏] ALTER TABLE {t} DROP COLUMN {c}  ✅")
        except sqlite3.Error as exc:
            print(f"    [跳过] {t}.{c}: {exc}")
    con.commit()
    broken = _dump(dst_db)
    con.close()
    if len(dropped) < 1:
        print("❌ 未造成任何缺列场景")
        return 1
    _save(f"{prefix}_broken.json", broken)
    print(f"[3] 破坏后快照 → {prefix}_broken.json")
    for t, c in dropped:
        print(f"    PRAGMA table_info({t}) 现列数 = {len(broken[t])}（基准 {len(aligned[t])}）；"
              f"'{c}' 在列? {'是' if c in _cols(broken, t) else '否 ← 已缺失'}")
        print(f"    现列: {_cols(broken, t)}")
    print(f"\n缺列清单（模型有 / 库没有）：{[(t, c) for t, c in dropped]}")
    return 0


def cmd_gate(dst_db: str, prefix: str) -> int:
    from sqlalchemy import create_engine, inspect

    from app.core.config import settings
    from app.core.schema_selfheal import ensure_columns, selfheal_columns

    broken = _load(f"{prefix}_broken.json")
    aligned = _load(f"{prefix}_aligned.json")

    print(f"[闸门开关] settings.schema_selfheal = {settings.schema_selfheal}"
          f"  (env SCHEMA_SELFHEAL={os.environ.get('SCHEMA_SELFHEAL')!r})")

    logs: list[tuple[str, str]] = []

    class _Cap:
        def warning(self, msg, *a):
            logs.append(("WARNING", msg % a if a else msg))

    eng = create_engine(f"sqlite:///{dst_db}")

    # 干跑（只报告，用于打印缺列清单——与 --apply 同一比对实现）
    if not settings.schema_selfheal:
        print("[闸门] 默认关闭 → selfheal_columns 只返回 0，不查库不改库")

    added = selfheal_columns(eng, _Cap())
    after = _dump(dst_db)
    _save(f"{prefix}_after.json", after)
    print(f"[闸门] selfheal_columns 返回补列数 = {added}")
    for lvl, msg in logs:
        print(f"[闸门日志] {lvl}: {msg}")

    # 断言 1：既有列一列不丢、类型/notnull/默认值/pk 逐位不变（不删列、不改类型、不改默认值）
    lost, changed = [], []
    for t, cols in broken.items():
        after_map = {c[0]: c for c in after.get(t, [])}
        for c in cols:
            if c[0] not in after_map:
                lost.append(f"{t}.{c[0]}")
            elif after_map[c[0]] != c:
                changed.append(f"{t}.{c[0]} {c[1:]} → {after_map[c[0]][1:]}")
    # 断言 2：模型侧列（基准快照）应已全部存在
    missing_after = [f"{t}.{c[0]}" for t, cols in aligned.items()
                     for c in cols if c[0] not in _cols(after, t)]
    # 破坏快照相对基准的缺口 = 本次期望补列数（重复跑时 = 0，用于演示幂等）
    need = [f"{t}.{c[0]}" for t, cols in aligned.items()
            for c in cols if c[0] not in _cols(broken, t)]

    print(f"\n[缺口] 破坏快照相对基准缺 {len(need)} 列 {need}")
    print(f"[断言 A] 既有列丢失 = {len(lost)} 个 {lost}")
    print(f"[断言 B] 既有列类型/默认值被改 = {len(changed)} 个 {changed}")
    print(f"[断言 C] 补列后仍缺（模型有库没有）= {len(missing_after)} 个 {missing_after}")

    if settings.schema_selfheal:
        # 开启态：缺列必须补回（after 列集合 == 基准），且未动既有列；重复跑时 added=0（幂等）
        ok = (not lost) and (not changed) and (not missing_after)
        for t in aligned:
            if _cols(aligned, t) != _cols(after, t):
                print(f"    ⚠️ {t} 列顺序/集合与基准不等：{_cols(aligned, t)} vs {_cols(after, t)}")
        print(f"\n结果：{'✅ 闸门把缺列补回、且未误删/未改既有列' if ok else '❌ 不达预期'}")
        return 0 if ok else 1
    ok = (not lost) and (not changed) and added == 0 and after == broken
    print(f"\n结果：{'✅ 默认关闭：一列未动（快照逐位相等）' if ok else '❌ 默认关闭却动了库'}")
    return 0 if ok else 1


def main() -> int:
    mode, dst_db, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
    return cmd_setup(dst_db, prefix) if mode == "setup" else cmd_gate(dst_db, prefix)


if __name__ == "__main__":
    raise SystemExit(main())
