# -*- coding: utf-8 -*-
"""一次性探针：证明三件套止损字段（entry_price/stop_price/risk_pct）在**测试库**真能落库。

背景（派单 20260911-0307 第三节 P0-1）：
    DSH 已把生产库 4 表 9 列补齐，但"代码写完 + 单测过" ≠ 线上可用。
    本探针走**真实 ORM 写入路径**（非单测 mock），把三字段写进 `stock_tool_test.db`
    再回读校验，贴原始输出作为"写入路径真能落库"的证据。

口径（守 §数据只读红线）：
    - DATABASE_URL 覆盖为测试库，**生产库全程只读**（脚本不打开生产库）；
    - 测试库若缺列，按 `ensure_schema_columns.py` 同口径幂等补列（只加不删）。

用法：
    cd backend && ../backend/.venv/Scripts/python.exe ../scripts/claude_three_piece_write_probe.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = ROOT / "data" / "stock_tool_test.db"
PROD_DB = ROOT / "data" / "stock_tool.db"

# 必须在 import app.* 之前覆盖（database.py 在 import 期就建 engine）
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["SCHEDULER_ENABLED"] = "false"  # 探针不触发任何定时任务
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import inspect, text  # noqa: E402

from app.core.database import SessionLocal, engine  # noqa: E402
from app.models.morning_pick import MorningPick  # noqa: E402
from app.models.tail_pick import TailPick  # noqa: E402

NEED = ["entry_price", "stop_price", "risk_pct"]
PROBE_TS = "999999.SZ"
PROBE_DATE = "1990-01-01"  # 明显标记，避免与真实数据混淆


def ensure_columns() -> list[str]:
    """幂等补列（只加不删），返回实际补了哪些。"""
    insp = inspect(engine)
    added: list[str] = []
    with engine.begin() as conn:
        for tname in ("morning_pick", "tail_pick"):
            have = {c["name"] for c in insp.get_columns(tname)}
            for col in NEED:
                if col in have:
                    continue
                ddl = f"ALTER TABLE {tname} ADD COLUMN {col} FLOAT"
                conn.execute(text(ddl))
                added.append(f"{tname}.{col}")
    return added


def main() -> int:
    print(f"[口径] engine.url = {engine.url}")
    assert "stock_tool_test.db" in str(engine.url), "必须指向测试库，禁止写生产库"
    assert PROD_DB.exists()  # 存在但脚本不打开

    added = ensure_columns()
    print(f"[补列] 测试库新增：{added or '无（已齐）'}")

    db = SessionLocal()
    try:
        # 幂等：先清掉上次探针行
        for model in (MorningPick, TailPick):
            db.query(model).filter(model.ts_code == PROBE_TS).delete()
        db.commit()

        m = MorningPick(
            pick_date=PROBE_DATE, ts_code=PROBE_TS, symbol="999999", name="探针-早盘",
            close=10.00, score=88.0, suggestion="观察", direction="hold",
            entry_price=10.00, stop_price=9.70, risk_pct=3.0,
        )
        t = TailPick(
            pick_date=PROBE_DATE, ts_code=PROBE_TS, symbol="999999", name="探针-尾盘",
            close=20.00, score=77.0, direction="buy", confidence="中",
            entry_price=20.00, stop_price=18.40, risk_pct=8.0,
        )
        db.add_all([m, t])
        db.commit()
        print(f"[写入] INSERT 行数：morning_pick=1 (id={m.id})  tail_pick=1 (id={t.id})")

        # 回读（新会话级查询，确保真落盘而非 ORM 身份映射缓存）
        db.expire_all()
        rm = db.query(MorningPick).filter(MorningPick.ts_code == PROBE_TS).one()
        rt = db.query(TailPick).filter(TailPick.ts_code == PROBE_TS).one()
        print(f"[回读] morning_pick entry={rm.entry_price} stop={rm.stop_price} risk={rm.risk_pct}")
        print(f"[回读] tail_pick    entry={rt.entry_price} stop={rt.stop_price} risk={rt.risk_pct}")

        assert (rm.entry_price, rm.stop_price, rm.risk_pct) == (10.00, 9.70, 3.0)
        assert (rt.entry_price, rt.stop_price, rt.risk_pct) == (20.00, 18.40, 8.0)
        print("[结论] PASS：三件套止损字段经 ORM 真实写读路径全部落库 ✅")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
