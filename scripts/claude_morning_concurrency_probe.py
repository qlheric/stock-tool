# -*- coding: utf-8 -*-
"""一次性质控探针：早盘宝「生成中互斥」——并发/重入只产生一批，库不膨胀。

背景（派单 20260911-0958 §七）：
    09:32:49 预跑 3 只 + 09:33:14 锁定 3 只 → 当天 `morning_pick` 6 行。根因不是 upsert，
    而是 **run_morning_screen 只在开头查「已完成锁定」、锁定却写在流程末尾**（约 25s 窗口），
    期间第二次调用查不到锁定 → 重新选股（竞价快照已变 → 选出不同的票）→ 又写一批。
    修复：`_exclusive_generate` 非阻塞锁（抢不到立即返回 status=generating）+ 先锁定后落库。

本探针证明三件事（对应 §七.1/.2/.4）：
    ① **双线程同时触发** → 恰好一个跑到锁定、另一个返回 generating（不重复选股）
    ② **当天库行数 = 锁定批 3 行**（不是 6 行，不是 0 行）
    ③ 流程结束后**顺序再调一次** → 返回锁定结果、库仍 3 行（幂等）

口径（守 §数据只读红线）：
    不碰生产库、不碰测试库副本 —— 一次性临时 sqlite + 临时锁定目录，走**真实 ORM/真实
    run_morning_screen 路径**，只在外部依赖（行情采集/评分/情绪）上打桩，跑完即删。

用法：
    cd backend && ../.venv/Scripts/python.exe ../scripts/claude_morning_concurrency_probe.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
_TMP_DIR = tempfile.mkdtemp(prefix="morning_conc_")
TMP_DB = Path(_TMP_DIR) / "probe.db"
TMP_CACHE = Path(_TMP_DIR) / "cache"
TMP_CACHE.mkdir()

# 必须在 import app.* 之前覆盖（database.py 在 import 期就建 engine）
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SCHEDULER_ENABLED"] = "false"
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import datetime as real_dt  # noqa: E402

from app.core.database import Base, SessionLocal, engine  # noqa: E402
import app.models  # noqa: E402,F401
from app.models.morning_pick import MorningPick  # noqa: E402
from app.services import morning_service as ms  # noqa: E402

Base.metadata.create_all(engine)

FAILS: list[str] = []
DATE = "2026-09-11"
# 假时钟：09:30（在 9:25~9:45 生成窗口内，避开 missed 分支）
NOW = real_dt.datetime(2026, 9, 11, 9, 30, 0)


class _FakeDT:
    """替换 morning_service.dt：只覆写日期/时间取值，time() 透传真实实现。"""

    date = SimpleNamespace(today=staticmethod(lambda: real_dt.date(2026, 9, 11)))
    datetime = SimpleNamespace(now=staticmethod(lambda: NOW))
    time = staticmethod(real_dt.time)


def _fake_spot() -> list[dict]:
    return [{"symbol": f"60000{i}", "name": f"票{i}", "price": 10.0 + i} for i in range(6)]


def _fake_scored(s: dict):
    return SimpleNamespace(symbol=s["symbol"], price=s["price"], score=80.0, detail={})


def _fake_refine(preliminary, top_n=10):
    """模拟 25s 长流程：睡 1.2s，让并发的第二个调用**必然**撞在流程中间。"""
    time.sleep(1.2)
    return [
        {
            "symbol": r.symbol,
            "ts_code": f"{r.symbol}.SH",
            "name": f"票{r.symbol[-1]}",
            "price": r.price,
            "refine_score": 90.0,
            "suggestion": "重点布局",
            "direction": "hold",
        }
        for r in preliminary[:3]
    ]


def _count_rows() -> int:
    db = SessionLocal()
    try:
        return db.query(MorningPick).filter(MorningPick.pick_date == DATE).count()
    finally:
        db.close()


PATCHES = {
    # morning_service 内部
    "dt": _FakeDT,
    "_emotion_gate": lambda today: None,
    "_fetch_spot": _fake_spot,
    "_score_one": _fake_scored,
    "_fund_trend_ok": lambda r: True,
    "_deep_refine": _fake_refine,
    "_apply_morning_dim_weights": lambda refined, env="": refined,
    "_suggestion_from": lambda r: "重点布局",
    "_backfill_morning": lambda: None,
    "compute_stats": lambda days=60: {},
    "_auction_signal": lambda spot: {},
    "_auction_trend": lambda sig: {},
    "_morning_cache_path": lambda today: TMP_CACHE / f"morning_{today}.json",
}
# 函数内 import 的外部依赖（patch 到其**定义模块**）
EXTERNAL = [
    patch("app.utils.trade_calendar.is_trade_day", lambda d: True),
    patch("app.utils.listing.new_stock_symbols", lambda n: set()),
    patch("app.services.stop_loss_service.auto_create_stop_rules", lambda *a, **k: None),
    patch("app.services.emotion_service.calc_emotion", lambda *a, **k: {}),
    patch("app.services.money_effect_gate.get_market_gate", lambda *a, **k: None),
]


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(label)


def main() -> int:
    print(f"[库] {TMP_DB}")
    print(f"[临时锁定目录] {TMP_CACHE}")
    print(f"[初始] 当天库行数 = {_count_rows()}")

    results: list[dict | None] = [None, None]
    barrier = threading.Barrier(2)

    def worker(i: int) -> None:
        barrier.wait()  # 两个线程同一瞬间起跑，最大化撞进流程中间的概率
        results[i] = ms.run_morning_screen(limit=10)

    with patch.multiple(ms, **PATCHES), EXTERNAL[0], EXTERNAL[1], EXTERNAL[2], EXTERNAL[3], EXTERNAL[4]:
        ts = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=30)

        print("\n[① 双线程并发触发]")
        statuses = sorted((r or {}).get("status", "ok(生成完成)") for r in results)
        print(f"  两次返回 status = {statuses}")
        gen = [r for r in results if (r or {}).get("status") == "generating"]
        full = [r for r in results if r and (r or {}).get("results")]
        check("恰好一次调用被互斥拦下（status=generating）", len(gen) == 1, f"拦下 {len(gen)} 次")
        check("恰好一次调用完整跑完并返回选股结果", len(full) == 1, f"跑完 {len(full)} 次")
        check("被拦下的那次**没有**返回任何选股结果", all(not g.get("results") for g in gen))

        print("\n[② 当天库行数]")
        n = _count_rows()
        check("当天 morning_pick 行数 = 锁定批 3 行（非 6 行）", n == 3, f"实际 {n} 行")

        print("\n[③ 无锁顺序重入（应返回锁定结果、库不膨胀）]")
        again = ms.run_morning_screen(limit=10)
        n2 = _count_rows()
        check("重入返回锁定结果而非重新选股", (again or {}).get("date") == DATE and bool(again.get("results")), f"date={again.get('date')}")
        check("重入后库行数仍为 3", n2 == 3, f"实际 {n2} 行")

        print("\n[④ 落库行仍按锁定批写入（幂等覆盖语义未被并发破坏）]")
        db = SessionLocal()
        try:
            rows = db.query(MorningPick).filter(MorningPick.pick_date == DATE).all()
            syms = sorted(r.symbol for r in rows)
        finally:
            db.close()
        print(f"  库内 symbol = {syms}")
        check("库内 symbol 与锁定批完全一致", syms == ["600000", "600001", "600002"], f"{syms}")

        print("\n[⑤ created_at 落库（§七.5：可区分批次写入时刻）]")
        db = SessionLocal()
        try:
            stamps = [r.created_at for r in db.query(MorningPick).filter(MorningPick.pick_date == DATE).all()]
        finally:
            db.close()
        print(f"  created_at = {stamps}")
        check("每行 created_at 均已写入（非 NULL）", len(stamps) == 3 and all(s is not None for s in stamps))

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} 项失败：" + "；".join(FAILS))
        return 1
    print("✅ 全部断言通过（5 组 / 9 项）")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)
    sys.exit(code)
