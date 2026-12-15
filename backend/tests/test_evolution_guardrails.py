# -*- coding: utf-8 -*-
"""自循环护栏 · 轻量三件套（B3）单测 —— 2026-12-16。

能红判据：
  · 单步超上限 ⇒ clamp 后每因子变动 ≤ max_step（不夹 = 红）；
  · 换手超上限 ⇒ ValueError，且 apply 不写任何东西（权重不变、快照不增）；
  · 回滚 ⇒ 权重精确恢复快照内容。
"""
from __future__ import annotations

import pytest

from app.services import evolution_guardrails as g


def test_clamp_caps_step():
    old = {"gm_qoq": 1.0, "cl_yoy": 1.0}
    out = g.clamp_weight_delta(old, {"gm_qoq": 3.0, "cl_yoy": 0.0}, max_step=0.25)
    assert out == {"gm_qoq": 1.25, "cl_yoy": 0.75}


def test_turnover_cap_blocks():
    old = {"gm_qoq": 1.0, "cl_yoy": 1.0}
    assert g.check_turnover_cap(old, {"gm_qoq": 1.2, "cl_yoy": 1.0}) == pytest.approx(0.1)
    with pytest.raises(ValueError):
        g.check_turnover_cap(old, {"gm_qoq": 2.0, "cl_yoy": 0.0}, max_turnover=0.5)


def test_apply_over_turnover_writes_nothing():
    from app.core.database import SessionLocal
    from app.models.factor_weight import FactorWeight
    from app.models.weight_snapshot import WeightSnapshot

    db = SessionLocal()
    try:
        FactorWeight.__table__.create(bind=db.get_bind(), checkfirst=True)
        WeightSnapshot.__table__.create(bind=db.get_bind(), checkfirst=True)
        db.query(FactorWeight).delete(); db.query(WeightSnapshot).delete(); db.commit()
        before = db.query(WeightSnapshot).count()
        with pytest.raises(ValueError):
            # 步长够小（|Δ|=0.5 在 max_step 0.5 内）但换手 0.5 > 上限 0.4 ⇒ 必须抛且不落库
            g.apply_with_snapshot(db, {"gm_qoq": 1.5, "cl_yoy": 0.5}, "vX", "2026-12-16", max_turnover=0.4)
        assert db.query(WeightSnapshot).count() == before
        assert db.query(FactorWeight).count() == 0
    finally:
        db.query(FactorWeight).delete(); db.query(WeightSnapshot).delete(); db.commit()
        db.close()


def test_apply_and_rollback_exact():
    from app.core.database import SessionLocal
    from app.models.factor_weight import FactorWeight
    from app.models.weight_snapshot import WeightSnapshot
    from app.services import factor_weight_service as fws

    db = SessionLocal()
    try:
        FactorWeight.__table__.create(bind=db.get_bind(), checkfirst=True)
        WeightSnapshot.__table__.create(bind=db.get_bind(), checkfirst=True)
        db.query(FactorWeight).delete(); db.query(WeightSnapshot).delete(); db.commit()
        res = g.apply_with_snapshot(db, {"gm_qoq": 1.3, "cl_yoy": 0.9}, "v1", "2026-12-16")
        assert fws.get_active_weights(db) == {"gm_qoq": 1.3, "cl_yoy": 0.9}
        rb = g.rollback_weights(db, res["snapshot_key"])
        assert rb["weights"] == {"gm_qoq": 1.0, "cl_yoy": 1.0}
        assert fws.get_active_weights(db) == {"gm_qoq": 1.0, "cl_yoy": 1.0}
    finally:
        db.query(FactorWeight).delete(); db.query(WeightSnapshot).delete(); db.commit()
        db.close()
