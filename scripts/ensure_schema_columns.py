# -*- coding: utf-8 -*-
"""模型↔生产库 schema 对齐（幂等 · 只加列不删列）—— 2026-09-11 DSH 立

背景（DSH 亲验发现）：生产库 `data/stock_tool.db` 与 ORM 模型存在**列漂移**——
模型里新增的字段没有对应的迁移，导致：
  1. `emotion_daily.prev_limit_down_avg_pct` 缺失 → 首页「今日结论」情绪部分 + 情绪落库
     全部抛 `sqlite3.OperationalError: no such column`（9-11 单日报错 27 次）；
  2. `morning_pick` / `tail_pick` 的 `entry_price/stop_price/risk_pct` 缺失 →
     三件套「止损字段」集成**写入即报错**（功能看似交付、实跑不通）；
  3. `strategy_evolution_replay.replay_batch/factor_snapshot` 缺失。

做法：`Base.metadata` 逐表比对 `PRAGMA table_info`，缺列则 `ALTER TABLE ... ADD COLUMN`
（SQLite 仅支持加列；**只增不删、不动既有列类型**，可反复执行）。所有新增列可空。

用法：
    python scripts/ensure_schema_columns.py                      # 生产库 · 干跑（只报告）
    python scripts/ensure_schema_columns.py --apply              # 生产库 · 执行
    python scripts/ensure_schema_columns.py --db <path> --apply  # 指定库（如 stock_tool_test.db）

注意：**必须用 `backend\\.venv\\Scripts\\python.exe` 跑**——系统 Python 没有 SQLAlchemy
（2026-09-11 Claude Code 实测踩到 `ModuleNotFoundError: sqlalchemy`）。

2026-09-12 起：比对/补列实现唯一源 = `app/core/schema_selfheal.py::ensure_columns`
（本脚本只是它的 CLI 外壳 + 应用启动闸门 `selfheal_columns` 共用同一份逻辑）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import create_engine  # noqa: E402

# 比对/补列实现唯一源在 app/core/schema_selfheal.py（2026-09-12 起：同一份逻辑既供本脚本
# 手动跑，也供应用启动闸门用，禁止再写第二套比对）
from app.core.schema_selfheal import ensure_columns  # noqa: E402

DEFAULT_DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
# 测试库同样要跟模型对齐（2026-09-11 Claude 发现 stock_tool_test.db 曾缺 6 列 → 集成测试写不进去）
TEST_DB = r"G:\workagent1\stock-tool\data\stock_tool_test.db"


def _db_path(argv: list[str]) -> str:
    if "--db" in argv:
        i = argv.index("--db")
        if i + 1 < len(argv):
            return argv[i + 1]
    return DEFAULT_DB


def main() -> int:
    apply = "--apply" in sys.argv
    db_path = _db_path(sys.argv)
    print(f"[库] {db_path}")
    eng = create_engine(f"sqlite:///{db_path}")
    total = ensure_columns(eng, apply=apply, log=print)
    print(f"\n{'已补列' if apply else '待补列'}：{total} 个")
    if not apply and total:
        print("→ 加 --apply 执行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
