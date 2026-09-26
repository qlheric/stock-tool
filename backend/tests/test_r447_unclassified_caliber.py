# -*- coding: utf-8 -*-
"""R447 `未分类` 两侧收口（`20260926-1310` DSH 派单 §一.2）。

判据：`refine_skills()` 的 L1 板块级技能**不得**落 `board:未分类` 行 —— 与参数侧
`strategy_evolve_params.py:463`（`if not bd or bd == "未分类":` 不入池）保持同一口径。

不变量：把 `evolution_service.py:1029` 的排除列表退回 `("全部",)` ⇒ 本测试**必红**
（`board:未分类` 会被写出）。即本测试的区分力由「能红一次」实测锁定。

边界：跑在隔离测试库（`conftest.py` 的 `test_db_guard` 保险丝），不触生产库、不改阈值/回退链。
"""
import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.evolution import EvolutionSkill, StrategyEvolution
from app.services.evolution_service import MIN_SAMPLES, refine_skills
from app.services.master_strategy_service import _board_of

ENV = "R447"
STYPE = "screener_breakout"  # 非污染冻结策略（frozen 名单仅 screener_value_pick）
# 无 `stock_board` 映射的代码段 ⇒ `_board_of` 走兜底分支返回 `未分类`
SYMS = ["9009%02d" % i for i in range(MIN_SAMPLES + 2)]


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 非测试库直接拒绝删除
        db.query(StrategyEvolution).filter(StrategyEvolution.environment == ENV).delete()
        db.query(EvolutionSkill).filter(EvolutionSkill.environment == ENV).delete()
        db.commit()
    finally:
        db.close()


def _seed() -> None:
    db = SessionLocal()
    try:
        for sym in SYMS:
            db.add(StrategyEvolution(
                trade_date="2026-09-25", strategy_type=STYPE,
                symbol=sym, ts_code="%s.SZ" % sym, name="模未%s" % sym[-2:],
                environment=ENV, pct_3d=5.0, pct_1d=3.0, win_3d=1, hit_3d=1,
                entry_price=10.0, stop_price=9.0, risk_pct=10.0, r_1d=2.0,
                factors="{}", created_at="2026-09-25 16:00:00",
            ))
        db.commit()
    finally:
        db.close()


def _keys(db) -> set:
    return {r[0] for r in db.execute(
        select(EvolutionSkill.skill_key).where(
            EvolutionSkill.environment == ENV,
            EvolutionSkill.strategy_type == STYPE)).fetchall()}


def test_unclassified_not_written_as_board_skill():
    """阳性对照与阴性判据同框：样本确实进了流程，但 `未分类` 不单独成组。"""
    db = SessionLocal()
    try:
        assert _board_of(db, "%s.SZ" % SYMS[0]) == "未分类", "前提：该代码段无板块映射"
    finally:
        db.close()

    _seed()
    refine_skills()

    db = SessionLocal()
    try:
        keys = _keys(db)
        assert "all" in keys, "阳性对照：L2 总技能应落行，否则样本没进流程，本判定无效；实际 %s" % keys
        assert "board:未分类" not in keys, "`未分类` 组不得落 L1 技能；实际 %s" % keys
        assert not any(k.startswith("board:未分类") for k in keys), keys
    finally:
        db.close()
