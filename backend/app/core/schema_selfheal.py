# -*- coding: utf-8 -*-
"""启动补列自愈闸门（灰度 · 默认关闭）—— 2026-09-12 派单 20260912-1235 立

病灶：`backend/app/` 里没有任何「启动补列兜底」——模型加列 → 库对齐全靠一次性手工迁移
（`ALTER TABLE` 只出现在 `.venv` 第三方库里），缺列时运行期直接 `no such column`。
本模块把 `scripts/ensure_schema_columns.py` 的「查缺列 → 补列」能力接到应用启动路径上：
**同一份比对实现**（脚本已改为 import 本模块，无第二套逻辑）。

铁律（派单 §二）：
  1. 只 `ADD COLUMN` —— 不 DROP / 不改类型 / 不改默认值（SQLite 本就只支持加列）；
  2. 失败不得阻塞启动：调用方（`app/main.py` lifespan）吞异常记日志；
  3. **默认关闭**：`SCHEMA_SELFHEAL` 未设置 / off → 完全不碰库；置 on/1/true/yes 才启用。

开关：`SCHEMA_SELFHEAL`（env 或 .env，字段见 `app/core/config.py::Settings.schema_selfheal`）。
"""
from __future__ import annotations

from typing import Callable, Optional

from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401  与脚本同款前置：触发全部 ORM 模型注册
from app.core.config import settings
from app.core.database import Base

Log = Callable[[str], None]


def _sql_type(col) -> str:
    """SQLAlchemy 列类型 → SQLite 类型名（够用即可：只用 ADD COLUMN 的宽松类型）。"""
    try:
        return col.type.compile(dialect=create_engine("sqlite://").dialect)
    except Exception:  # noqa: BLE001
        return "TEXT"


def ensure_columns(eng, apply: bool = False, log: Optional[Log] = None) -> int:
    """按 ORM 模型逐表比对库表，缺列则 `ALTER TABLE ... ADD COLUMN`；返回命中列数。

    **幂等**：只增不删、不动既有列类型，可反复执行。整表缺失走 create_all，不在本函数职责内。
    `apply=False` 只报告（干跑）；`log` 为输出回调（脚本传 print，启动闸门不传即静默）。
    """
    say: Log = log or (lambda _m: None)
    insp = inspect(eng)
    total = 0
    with eng.begin() as conn:
        for tname, table in Base.metadata.tables.items():
            if not insp.has_table(tname):
                say(f"[跳过] {tname}：整表缺失（应走 create_all，不在此闸门职责内）")
                continue
            dbcols = {c["name"] for c in insp.get_columns(tname)}
            for col in table.columns:
                if col.name in dbcols:
                    continue
                ddl = f"ALTER TABLE {tname} ADD COLUMN {col.name} {_sql_type(col)}"
                say(("[执行] " if apply else "[待执行] ") + ddl)
                if apply:
                    conn.execute(text(ddl))
                total += 1
    return total


def selfheal_columns(eng, logger) -> int:
    """启动闸门：`SCHEMA_SELFHEAL` 开启才补列，补了记**一行** WARNING；默认关则直接返回 0。

    返回补齐的列数（未开或无需补 = 0）。异常由调用方（`app/main.py` lifespan）兜住，
    保证任何情况下都不阻塞启动。
    """
    if not settings.schema_selfheal:
        return 0  # 默认 off：连 PRAGMA 都不查一次（零副作用）
    added = ensure_columns(eng, apply=True)
    if added:
        logger.warning(
            "schema 自愈（SCHEMA_SELFHEAL 已开）：库缺 %d 列，已 ADD COLUMN 补齐（只增不删）", added
        )
    return added
