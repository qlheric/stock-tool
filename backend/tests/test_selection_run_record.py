"""选股层「完成记录」验收（DSH 派单 `20260925-1921` · P2）。

两块：
  A **生产者侧** `evolution_service._record_selection_completion` —— 写入门与幂等 upsert，
    核心一条：**0 合格也必须留下记录**（§三.1 关键条），否则 `empty` 态依旧不可达。
  B **消费侧** 与轮次解耦 —— 造「`evolution_round` 在 ＋ 0 条 ＋ **无**完成记录 ⇒ `failed`」，
    再补上记录 ⇒ 同一轮次下变 `empty`。这条钉的是 `20260925-1921` §二 的裁定：
    ② 的凭据是**完成记录**，不再是轮次（旧版拿轮次凑 ② 就等于把死代码当功能）。

用合成日期 `1990-02-*`，不碰任何真实交易日数据。
"""
from __future__ import annotations

import pytest

D1 = "1990-02-01"   # 生产者侧专用
D2 = "1990-02-02"   # 消费者侧专用
ALL_DATES = (D1, D2)
MIN13 = 13


@pytest.fixture()
def _clean(test_db_guard):
    """测试库隔离 + 用后即清（三个表一起清）。"""
    from app.core.database import SessionLocal
    from app.models.evolution import StrategyEvolution
    from app.models.master_strategy import EvolutionRound
    from app.models.selection_run import SelectionRun

    def _purge():
        db = SessionLocal()
        try:
            test_db_guard(db)
            for model in (StrategyEvolution, EvolutionRound, SelectionRun):
                db.query(model).filter(model.trade_date.in_(ALL_DATES)).delete(
                    synchronize_session=False
                )
            db.commit()
        finally:
            db.close()

    _purge()
    yield
    _purge()


def _write(date: str, *, qualified: int, attempted: int, ready: bool) -> bool:
    """直接调生产者那一行代码（不跑选股器 —— 跑一次要 15 min，验收要能秒级复现）。"""
    from app.core.database import SessionLocal
    from app.services.evolution_service import _record_selection_completion

    db = SessionLocal()
    try:
        ok = _record_selection_completion(
            db, date, qualified_count=qualified, attempted=attempted, indicators_ready=ready
        )
        db.commit()
        return ok
    finally:
        db.close()


def _rows(date: str):
    from app.core.database import SessionLocal
    from app.models.selection_run import SelectionRun

    db = SessionLocal()
    try:
        return db.query(SelectionRun).filter(SelectionRun.trade_date == date).all()
    finally:
        db.close()


# --------------------------------------------------------- A 生产者侧：写入门

def test_writes_record_even_when_zero_qualified(_clean):
    """★ 0 合格照样留记录（§三.1 关键条）—— 这正是 `empty` 态可达的前提。"""
    assert _write(D1, qualified=0, attempted=MIN13, ready=True) is True
    rows = _rows(D1)
    assert len(rows) == 1
    assert rows[0].qualified_count == 0
    assert rows[0].ran_at  # 真正跑完的时刻必须落盘
    assert rows[0].as_of  # 数据日期必须落盘
    assert rows[0].strategies_attempted == MIN13


def test_not_written_when_indicators_not_ready(_clean):
    """指标未就绪窗里跑的那次**不算跑完** ⇒ 不写记录（09-15/09-16 病灶形态）。"""
    assert _write(D1, qualified=0, attempted=MIN13, ready=False) is False
    assert _rows(D1) == []


def test_not_written_when_strategies_partial(_clean):
    """13 条没跑全（如导入失败 / 单条异常）⇒ 不写记录（缺失必须响亮，不冒充「跑完了」）。"""
    assert _write(D1, qualified=5, attempted=MIN13 - 1, ready=True) is False
    assert _rows(D1) == []


def test_upsert_is_idempotent(_clean):
    """同日重跑（21:00 兜底）⇒ 就地更新、不新增行；`ran_at` 刷新。"""
    assert _write(D1, qualified=0, attempted=MIN13, ready=True) is True
    first = _rows(D1)[0]
    first_ran_at = first.ran_at
    assert _write(D1, qualified=7, attempted=MIN13, ready=True) is True
    rows = _rows(D1)
    assert len(rows) == 1, "同日必须只有一行（uq_selection_run_date）"
    assert rows[0].qualified_count == 7
    assert rows[0].ran_at >= first_ran_at


# ------------------------------------- A2 生产者侧：**接线**端到端（不是只测 helper）

def test_record_daily_strategies_wires_completion_on_zero_qualified(tmp_path, monkeypatch):
    """跑**真函数** `record_daily_strategies`（选股器全桩），断言「0 合格也留记录」。

    为什么要这条（不只是上一组 helper 测试）：helper 绿 ≠ 接线对（`#186`「脚本假定 ≠ 盘上事实」）。
    本条覆盖接线三处：① `indicators_ready` 真被接住；② 13 条策略跑道 → `attempted` 数得对；
    ③ `flush → 计数 → 写记录 → 一次 commit` 的顺序真落盘。

    **隔离**：`evo.SessionLocal` 换绑到 `tmp_path` 上的空库（`create_all` 建全表）⇒
    不碰测试库、不碰生产库、不依赖库里既有数据；推送口 `_notify_agent` 打成空操作
    （全 0 告警会真推）。
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401
    from app.core.database import Base
    from app.models.selection_run import SelectionRun
    from app.services import evolution_service as evo
    from app.services import screener_service as ss

    eng = create_engine(f"sqlite:///{(tmp_path / 'sel.db').as_posix()}")
    Base.metadata.create_all(bind=eng)
    TmpSession = sessionmaker(bind=eng)
    monkeypatch.setattr(evo, "SessionLocal", TmpSession)
    monkeypatch.setattr("app.utils.trade_calendar.is_trade_day", lambda _d: True)
    monkeypatch.setattr(evo, "_wait_indicator_ready", lambda *a, **k: True)
    monkeypatch.setattr(evo, "_snapshot_environment", lambda _db: {"environment": "测试"})
    monkeypatch.setattr(evo, "_load_locked", lambda _n, _t: {})
    monkeypatch.setattr(evo, "_fill_risk_fields", lambda _r, _db, _t: 0)
    # 8 条核心 + 5 条行业 = 13 条「跑全」，**每条 total 都是 0** ⇒ 真·零合格
    monkeypatch.setattr(ss, "CORE_EVOLUTION_STRATEGIES", [f"s{i}" for i in range(8)])
    monkeypatch.setattr(ss, "run_screener", lambda **k: {"total": 0, "results": []})
    monkeypatch.setattr(ss, "list_industries", lambda: [{"industry": f"IND{i}"} for i in range(5)])
    monkeypatch.setattr(ss, "run_industry_screener", lambda *a, **k: {"total": 0, "results": []})
    monkeypatch.setattr("app.collectors.jobs._notify_agent", lambda *a, **k: None)

    res = evo.record_daily_strategies()

    assert res["selection_run_written"] is True, "13 条跑全 ⇒ 必须写完成记录"
    assert res["selection_qualified"] == 0, "桩造的就是零合格"
    db = TmpSession()
    try:
        rows = db.query(SelectionRun).all()
    finally:
        db.close()
    assert len(rows) == 1
    assert rows[0].trade_date == res["date"]
    assert rows[0].qualified_count == 0, "★ 0 合格必须留下记录（§三.1 关键条）"
    assert rows[0].strategies_attempted == 13
    assert rows[0].ran_at
    # 消费侧同一输入（该日 0 条选股行）⇒ 落 empty（数据层事实），不是 failed
    from app.services.ultimate_strategy_service import _selection_state

    db = TmpSession()
    try:
        assert _selection_state(db, res["date"])["state"] == "empty"
    finally:
        db.close()


# --------------------------------------------- B 消费侧：② 的凭据是记录，不是轮次

def test_round_alone_does_not_make_empty(_clean):
    """轮次在 ＋ 0 条 ＋ **无完成记录** ⇒ `failed`；补上完成记录 ⇒ 同一轮次下变 `empty`。

    前半段 = 旧判据的证伪器（旧版按轮次判会得 `empty`）；后半段 = 新判据的正例。
    两段的**唯一差别**就是那条完成记录 ⇒ 判据吃的是记录，不是轮次。
    """
    from app.core.database import SessionLocal
    from app.models.master_strategy import EvolutionRound
    from app.models.selection_run import SelectionRun
    from app.services.ultimate_strategy_service import _selection_state

    db = SessionLocal()
    try:
        db.add(EvolutionRound(round_no=900099, trade_date=D2))
        db.commit()
    finally:
        db.close()

    def _state() -> dict:
        db = SessionLocal()
        try:
            return _selection_state(db, D2)
        finally:
            db.close()

    st = _state()
    assert st["state"] == "failed", "只有轮次、没有完成记录 ⇒ 不许判 empty"
    assert "未产出" in st["reason"]
    assert st["evidence"]["round_exists"] is True  # 轮次登记仍在（只是不参与判定）
    assert st["evidence"]["run_ran_at"] is None

    db = SessionLocal()
    try:
        db.add(SelectionRun(trade_date=D2, ran_at="1990-02-02 20:06:00", qualified_count=0,
                            as_of=D2, strategies_attempted=MIN13, note="合成：跑完但零合格"))
        db.commit()
    finally:
        db.close()

    st2 = _state()
    assert st2["state"] == "empty"
    assert "已跑完" in st2["reason"]
    assert st2["evidence"]["run_qualified"] == 0
    assert st2["evidence"]["round_exists"] is True  # 同一条轮次，状态变了 ⇒ 凭据不是轮次
