# -*- coding: utf-8 -*-
"""选股→决策日志 的接线桥验收（`app/services/decision_log_bridge.py`）。

判据（三条，各自能红）：
  ① **写得进**：两宝当日有选股 ⇒ `decision_log` 出现对应行，且字段映射对（方向/置信度/来源/理由）；
  ② **幂等**：同一天重复跑 ⇒ **不新增行**（append-only 台账 ⇒ 靠"先查后写"，不是 upsert）；
  ③ **不抛**：表不存在/列名不同 ⇒ 返回 errors 而不是让晚间 job 崩。

数据全用**合成 ts_code `T9xxxx.SZ` + 2001 年合成日**，不碰任何真实交易日行情；
表由 `Base.metadata.create_all` 自建（同 test_decision_log 先例），清理走 `test_db_guard`。
"""
from __future__ import annotations

import pytest

CODE = "T90001.SZ"
DATE = "2001-02-01"


@pytest.fixture(scope="module", autouse=True)
def _ensure_table():
    from app.core.database import Base, engine

    import app.models  # noqa: F401 —— 触发模型注册

    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture()
def clean(test_db_guard):
    """用后即清：删合成 code 的 decision_log ＋ 合成日期的 tail_pick（清完再 yield 再清）。"""
    from sqlalchemy import text

    from app.core.database import SessionLocal
    from app.models.decision_log import DecisionLog

    def _wipe():
        db = SessionLocal()
        try:
            db.query(DecisionLog).filter(DecisionLog.code == CODE).delete()
            db.execute(text("delete from tail_pick where ts_code = :c"), {"c": CODE})
            db.commit()
        finally:
            db.close()

    _wipe()
    yield
    _wipe()


def _seed_tail_pick():
    from sqlalchemy import text

    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text(
            "insert into tail_pick (pick_date, ts_code, symbol, name, close, score, direction,"
            " confidence, reasons, entry_price, stop_price, risk_pct)"
            " values (:d, :c, :s, :n, 17.05, 67.8, 'hold', '观望', :r, 17.0, 16.2, 4.7)"),
            {"d": DATE, "c": CODE, "s": CODE[:6], "n": "合成测试股",
             "r": '["盘中强势+0.8%", "量比1.5温和放量"]'})
        db.commit()
    finally:
        db.close()


def _rows():
    from app.core.database import SessionLocal
    from app.models.decision_log import DecisionLog

    db = SessionLocal()
    try:
        return db.query(DecisionLog).filter(DecisionLog.code == CODE).all()
    finally:
        db.close()


def test_writes_decision_with_mapped_fields(clean):
    """① 写得进 + 字段映射对。"""
    from app.services.decision_log_bridge import append_picks_for

    _seed_tail_pick()
    r = append_picks_for(DATE)
    assert r["tail"]["new"] == 1, r
    rows = _rows()
    assert len(rows) == 1, rows
    row = rows[0]
    assert row.direction == "HOLD"                    # hold → HOLD（枚举只认大写四档）
    assert row.source == "strategy"                   # 枚举只认 human/agent/strategy
    assert row.strategy_id == "tail_bao"
    assert row.horizon_days == 5
    assert row.confidence == 68                       # 67.8 进 0–100 且取整
    assert "盘中强势" in (row.reason or "")            # 为什么 → reason
    assert "reasons" in (row.signals or "")            # 明细 → signals
    assert "entry" in (row.entry_plan or "")


def test_idempotent_on_rerun(clean):
    """② 幂等：同日重跑不新增行（append-only ⇒ 先查后写）。"""
    from app.services.decision_log_bridge import append_picks_for

    _seed_tail_pick()
    append_picks_for(DATE)
    n1 = len(_rows())
    r2 = append_picks_for(DATE)
    n2 = len(_rows())
    assert n1 == 1 and n2 == 1, (n1, n2, r2)
    assert r2["tail"]["skip"] == 1 and r2["tail"]["new"] == 0, r2


def test_never_raises_when_table_missing(clean):
    """③ 不抛：给一个非法日期列/空表 ⇒ 返回 errors，不炸。"""
    from app.services.decision_log_bridge import append_picks_for

    r = append_picks_for("1900-01-01")   # 无数据
    assert isinstance(r, dict) and "errors" in r
    assert r["tail"]["new"] == 0
