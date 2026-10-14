# -*- coding: utf-8 -*-
"""一次性质控探针：早盘宝落库「按天幂等」——同一天连跑 3 批，库行数只等于最后一批。

背景（派单 20260911-0958 §五）：
    09:32:49 预跑 3 只 + 09:33:14 锁定 3 只 → `morning_pick` 当天 **6 行**，
    而页面 `/morning/screen` 只显示锁定批 3 只，`picked` 计数与明细不一致。
    修复：`_record_morning_picks` 写前先清当天全部行，再整批覆盖写入。

口径（守 §数据只读红线）：
    **不碰生产库、也不碰测试库副本** —— 用一次性临时 sqlite（`create_all` 建表），
    只走**真实 ORM 写入路径**（非 mock 函数），跑完即删，对任何既有库零影响。

用法：
    cd backend && ../.venv/Scripts/python.exe ../scripts/claude_morning_idempotent_probe.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TMP_DIR = tempfile.mkdtemp(prefix="morning_idem_")
TMP_DB = Path(_TMP_DIR) / "probe.db"

# 必须在 import app.* 之前覆盖（database.py 在 import 期就建 engine）
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SCHEDULER_ENABLED"] = "false"  # 探针不触发任何定时任务
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.core.database import Base, SessionLocal, engine  # noqa: E402
import app.models  # noqa: E402,F401  # 注册全部模型到 metadata
from app.models.morning_pick import MorningPick  # noqa: E402
from app.services.morning_service import _record_morning_picks  # noqa: E402

Base.metadata.create_all(engine)

FAILS: list[str] = []


def _batch(codes: list[str]) -> list[dict]:
    """按 `_record_morning_picks` 期望的字段造一批入选结果。"""
    return [
        {
            "ts_code": c,
            "symbol": c.split(".")[0],
            "name": f"探针{c.split('.')[0]}",
            "refine_score": 1.0,
            "suggestion": "观察",
            "direction": "hold",
        }
        for c in codes
    ]


def _rows() -> list[tuple[str, str]]:
    """回读 (pick_date, ts_code)，按 ts_code 排序。"""
    db = SessionLocal()
    try:
        return sorted((r.pick_date, r.ts_code) for r in db.query(MorningPick).all())
    finally:
        db.close()


def check(label: str, got, expect) -> None:
    ok = got == expect
    print(f"  [{label}] {'✅' if ok else '❌'}")
    print(f"      实际: {got}")
    if not ok:
        print(f"      期望: {expect}")
        FAILS.append(label)


B1 = ["600001.SH", "600002.SH", "600003.SH"]
B2 = ["600011.SH", "600012.SH", "600013.SH", "600014.SH", "600015.SH"]
B3 = ["600021.SH", "600022.SH", "600023.SH"]

print("[1] 第 1 批（预跑 3 只）落库")
_record_morning_picks(_batch(B1), {})
check("第 1 批后 3 行", len(_rows()), 3)

print("[2] 第 2 批（锁定 5 只，与第 1 批**股票全不同**）→ 必须覆盖，而非累加")
_record_morning_picks(_batch(B2), {})
got = _rows()
check("第 2 批后仍只 5 行（未膨胀成 8 行）", len(got), 5)
check("库内只剩第 2 批的票", [c for _, c in got], sorted(B2))

print("[3] 第 3 批（锁定 3 只）+ 同一批**连跑 3 次** → 行数不得增长")
_record_morning_picks(_batch(B3), {})
_record_morning_picks(_batch(B3), {})
_record_morning_picks(_batch(B3), {})
got = _rows()
check("连跑 3 次后仍只 3 行", len(got), 3)
check("库内只剩第 3 批的票", [c for _, c in got], sorted(B3))
check("pick_date 全部为当天", sorted({d for d, _ in got}), [__import__("datetime").date.today().isoformat()])

print("[4] 空批（当日无入选）→ 不动既有数据")
_record_morning_picks([], {})
check("空批后仍 3 行", len(_rows()), 3)

shutil.rmtree(_TMP_DIR, ignore_errors=True)  # 临时库即删
print()
if FAILS:
    print(f"❌ 失败 {len(FAILS)} 项: {FAILS}")
    sys.exit(1)
print("✅ 早盘宝按天幂等：同一天连跑 3 批，库行数 = 最后一批（零膨胀）")
