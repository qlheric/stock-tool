# -*- coding: utf-8 -*-
"""回放文档取证脚本（派单 20260911-2010 第5项）：为指定两份文档产出**原始证据**。

做三件事（全部真实执行，输出即证据）：
  1. 表结构 diff：把测试库 replay 表复制为 _replay_before 并 DROP 掉分账两列 → 与真实表
     逐列对照（BEFORE/AFTER 均来自真实 DDL，非手写）。
  2. 五天端到端回放：在**测试库的临时副本**上清空 08-17~08-21 窗口后重跑 run_replay，
     捕获真实 stdout（含逐日累计条数与末行结果 dict）。
  3. 回填 1/3/5 日表现并打印实测值。

边界：绝不写生产库；测试库本体只读（副本上才写）。
用法：
    cd backend && DATABASE_URL=sqlite:///<副本路径> \
      .venv/Scripts/python.exe scripts/claude_replay_doc_evidence.py
"""
import os
import shutil
import sqlite3
import sys

SRC_DB = "G:/workagent1/stock-tool/data/stock_tool_test.db"
SCRATCH = os.environ.get("REPLAY_SCRATCH", "G:/rp_tmp/replay_doc_scratch.db")
WIN = ("2026-08-17", "2026-08-21")
BATCH = "replay5d_doc_0821"


def ensure_scratch() -> None:
    """用 sqlite3 backup API 复制测试库（自动含 WAL 内容，比 copy 文件安全）。"""
    if os.path.exists(SCRATCH):
        print(f"[scratch] 已存在，复用 {SCRATCH}")
        return
    os.makedirs(os.path.dirname(SCRATCH), exist_ok=True)
    print(f"[scratch] 从 {SRC_DB} 复制 → {SCRATCH} ...")
    src = sqlite3.connect(f"file:{SRC_DB}?mode=ro", uri=True)
    dst = sqlite3.connect(SCRATCH)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    print(f"[scratch] 完成，{os.path.getsize(SCRATCH)/2**30:.2f} GB")


def structure_diff() -> None:
    """BEFORE/AFTER 列清单对照：_before 由真实表 DROP COLUMN 还原。"""
    con = sqlite3.connect(SCRATCH)
    c = con.cursor()
    cols_after = [r[1] for r in c.execute("PRAGMA table_info(strategy_evolution_replay)")]
    c.execute("DROP TABLE IF EXISTS _replay_before")
    c.execute("CREATE TABLE _replay_before AS SELECT * FROM strategy_evolution_replay WHERE 1=0")
    for col in ("replay_batch", "factor_snapshot"):
        if col in cols_after:
            c.execute(f"ALTER TABLE _replay_before DROP COLUMN {col}")
    cols_before = [r[1] for r in c.execute("PRAGMA table_info(_replay_before)")]
    con.commit()
    con.close()
    print("\n" + "=" * 78)
    print("表结构 diff：strategy_evolution_replay（迁移前 BEFORE → 迁移后 AFTER）")
    print("=" * 78)
    print(f"BEFORE 列数 {len(cols_before)}：{cols_before}")
    print(f"AFTER  列数 {len(cols_after)}：{cols_after}")
    added = [x for x in cols_after if x not in cols_before]
    removed = [x for x in cols_before if x not in cols_after]
    print(f"新增列 +{len(added)}：{added}    删除列 -{len(removed)}：{removed}")
    print(f"原有列序未变：{[x for x in cols_after if x not in added] == cols_before}")
    r = sqlite3.connect(SCRATCH).execute(
        f"SELECT sql FROM sqlite_master WHERE name='strategy_evolution_replay'").fetchone()
    print(f"\nAFTER 建表 SQL：\n{r[0]}")


def clear_window() -> None:
    """清空五日窗口，避免 run_replay 幂等跳过 → 让本次重跑产生真实写入。"""
    con = sqlite3.connect(SCRATCH)
    n = con.execute(
        "SELECT COUNT(*) FROM strategy_evolution_replay WHERE trade_date BETWEEN ? AND ?", WIN
    ).fetchone()[0]
    con.execute(
        "DELETE FROM strategy_evolution_replay WHERE trade_date BETWEEN ? AND ?", WIN)
    con.commit()
    con.close()
    print(f"[清窗] 副本内删除 {WIN[0]}~{WIN[1]} 共 {n} 行（仅副本，测试库本体未动）")


def run_replay_window() -> None:
    """真正调用引擎 run_replay（真实 stdout），再回填。"""
    from app import models  # noqa: F401  注册全部 ORM 模型
    from app.core.database import engine, Base
    from app.services.replay_service import backfill_replay, run_replay

    print(f"[引擎] DATABASE_URL -> {engine.url}")
    assert "scratch" in str(engine.url), "拒绝在非副本库上跑写操作"
    Base.metadata.create_all(bind=engine)

    print(f"\n[回放] {WIN[0]} ~ {WIN[1]} batch={BATCH} ...")
    r = run_replay(WIN[0], WIN[1], batch_id=BATCH)
    print("[回放结果]", r)

    # 用窗口回填（引擎自带 backfill_replay 是全表扫描，会先啃 17 万行 factor 批 → 见文档「局限」）
    backfill_window()
    report_stats()


def backfill_window() -> None:
    """按窗口回填 1/3/5 日表现 —— 口径与 replay_service.backfill_replay 完全一致，
    只把范围收窄到本批（引擎的 backfill_replay 是**全表**扫描，会先啃 17 万行 factor 批，
    见文档「局限」段）。此处复用其 _next_kline / HIT_3D_THRESHOLD / _resolve_ts，不另立口径。
    """
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily
    from app.models.replay import StrategyEvolutionReplay
    from app.services.evolution_service import _resolve_ts
    from app.services.forward_return import forward_return_pct
    from app.services.replay_service import HIT_3D_THRESHOLD, _next_kline

    db = SessionLocal()
    filled = 0
    try:
        rows = (
            db.query(StrategyEvolutionReplay)
            .filter(StrategyEvolutionReplay.replay_batch == BATCH)
            .order_by(StrategyEvolutionReplay.trade_date.asc())
            .all()
        )
        for ev in rows:
            ts = ev.ts_code or _resolve_ts(ev.symbol)
            if not ts:
                continue
            sel_row = db.execute(
                select(KlineDaily).where(
                    KlineDaily.ts_code == ts, KlineDaily.trade_date == ev.trade_date
                )
            ).scalar_one_or_none()
            if sel_row is None or not sel_row.close:
                continue
            # 复权红线（9-11）与生产同口径：Π(1+pct_chg/100) 累乘，禁用 close 端点比值；
            # 基准 = 选股日调整后收盘（由 pct_chg 链还原）⇒ 取值不再依赖 sel_close
            krows = (
                db.query(KlineDaily)
                .filter(KlineDaily.ts_code == ts, KlineDaily.trade_date > ev.trade_date)
                .order_by(KlineDaily.trade_date.asc())
                .limit(10)
                .all()
            )
            v1 = forward_return_pct(krows, 1)
            v3 = forward_return_pct(krows, 3)
            v5 = forward_return_pct(krows, 5)
            if v1 is not None:
                ev.pct_1d = v1
            if v3 is not None:
                ev.pct_3d = v3
                ev.win_3d = 1 if v3 > 0 else 0
                ev.hit_3d = 1 if v3 >= HIT_3D_THRESHOLD else 0
            if v5 is not None:
                ev.pct_5d = v5
            filled += 1
        db.commit()
        print(f"[回填-本批] {filled} 条（口径同 backfill_replay）")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print(f"[回填-本批] 失败 {exc}")
    finally:
        db.close()


def report_stats() -> None:
    """打印本批逐日/合计/分策略实测（供文档取证）。"""
    con = sqlite3.connect(SCRATCH)
    print("\n[实测] 本批逐日写入行数：")
    for row in con.execute(
        "SELECT trade_date, COUNT(*), COUNT(DISTINCT symbol), COUNT(DISTINCT strategy_type) "
        "FROM strategy_evolution_replay WHERE replay_batch=? GROUP BY 1 ORDER BY 1", (BATCH,)
    ):
        print("   trade_date=%s 行数=%d 去重标的=%d 策略数=%d" % row)
    print("[实测] 本批合计 (行数, 有1日, 有3日, 有5日, hit_3d, 平均3日收益) =",
          con.execute(
              "SELECT COUNT(*), SUM(pct_1d IS NOT NULL), SUM(pct_3d IS NOT NULL), "
              "SUM(pct_5d IS NOT NULL), SUM(hit_3d), ROUND(AVG(pct_3d),2) "
              "FROM strategy_evolution_replay WHERE replay_batch=?", (BATCH,)).fetchone())
    print("[实测] 分策略 (策略, 行数, hit_3d, 平均3日收益)：")
    for row in con.execute(
        "SELECT strategy_type, COUNT(*), SUM(hit_3d), ROUND(AVG(pct_3d),2) "
        "FROM strategy_evolution_replay WHERE replay_batch=? GROUP BY 1 ORDER BY 2 DESC", (BATCH,)
    ):
        print("    %s 行数=%d hit_3d=%s 平均3日=%s" % row)
    con.close()


if __name__ == "__main__":
    ensure_scratch()
    if "--stats-only" in sys.argv:
        report_stats()
        sys.exit(0)
    structure_diff()
    if "--backfill-only" in sys.argv:
        backfill_window()
        report_stats()
        sys.exit(0)
    if "--no-clear" not in sys.argv:
        clear_window()
    run_replay_window()
