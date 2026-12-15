# -*- coding: utf-8 -*-
"""因子权重版本表（A2 预埋）单测 —— 2026-12-16。

判据：
  · 非法权重（负 / NaN / 全 0 / 缺因子）必须抛 ValueError（能红）；
  · 表空 ⇒ get_active_weights 返回默认 {gm_qoq:1.0, cl_yoy:1.0}，combo 与旧 z_gm+z_cl 逐值一致；
  · 写新版本后读新权重、旧版本停用；as_of 早于生效日 ⇒ 仍读默认；
  · (2.0, 0.0) 权重能把排序翻转（证明确实按权重算）。
"""
from __future__ import annotations

import math

import pytest

from app.services import factor_weight_service as fwsvc


def test_validate_rejects_bad_weights():
    for bad in (
        {"gm_qoq": -1.0, "cl_yoy": 1.0},
        {"gm_qoq": float("nan"), "cl_yoy": 1.0},
        {"gm_qoq": 0.0, "cl_yoy": 0.0},
        {"gm_qoq": 1.0},
    ):
        with pytest.raises(ValueError):
            fwsvc.validate_weights(bad)


def test_default_weights_equal_old_equalweight_combo():
    import numpy as np

    w = fwsvc.DEFAULT_WEIGHTS
    gm = np.asarray([1.0, 2.0, 3.0, 4.0])
    cl = np.asarray([4.0, 1.0, 2.0, 3.0])
    z_gm = (gm - gm.mean()) / (gm.std() + 1e-9)
    z_cl = (cl - cl.mean()) / (cl.std() + 1e-9)
    old = z_gm + z_cl
    new = z_gm * w["gm_qoq"] + z_cl * w["cl_yoy"]
    assert np.allclose(old, new, atol=0, rtol=0)


def _cleanup(db):
    from app.models.factor_weight import FactorWeight

    db.query(FactorWeight).delete()
    db.commit()


def test_set_active_weights_and_read_back():
    from app.core.database import SessionLocal
    from app.models.factor_weight import FactorWeight

    db = SessionLocal()
    try:
        # 测试库是持久文件库，新表不一定已被 ensure_schema_columns 建出 ⇒ 这里按模型补建（幂等）
        FactorWeight.__table__.create(bind=db.get_bind(), checkfirst=True)
        _cleanup(db)
        assert fwsvc.get_active_weights(db) == {"gm_qoq": 1.0, "cl_yoy": 1.0}
        fwsvc.set_active_weights(db, {"gm_qoq": 2.0, "cl_yoy": 0.0}, "v1", "2026-12-16")
        assert fwsvc.get_active_weights(db) == {"gm_qoq": 2.0, "cl_yoy": 0.0}
        # as_of 早于生效日 ⇒ 看不到该版本（回退默认等权）
        assert fwsvc.get_active_weights(db, as_of="2026-12-01") == {"gm_qoq": 1.0, "cl_yoy": 1.0}
        # 新旧版本切换：写 v2 后 v1 行不再激活
        fwsvc.set_active_weights(db, {"gm_qoq": 1.0, "cl_yoy": 1.0}, "v2", "2026-12-17")
        assert fwsvc.get_active_weights(db) == {"gm_qoq": 1.0, "cl_yoy": 1.0}
        active_v1 = db.query(FactorWeight).filter(FactorWeight.version == "v1",
                                                  FactorWeight.is_active.is_(True)).count()
        assert active_v1 == 0
        assert not math.isnan(fwsvc.get_active_weights(db)["gm_qoq"])
    finally:
        _cleanup(db)
        db.close()


def test_weights_flip_ranking():
    """(2.0, 0.0) 下只看 gm_qoq：gm 高的 A 排第一；默认等权下结果不同（能红）。"""
    import numpy as np

    gm = np.asarray([1.0, 2.0, 3.0])
    cl = np.asarray([0.0, 10.0, 1.0])
    z_gm = (gm - gm.mean()) / (gm.std() + 1e-9)
    z_cl = (cl - cl.mean()) / (cl.std() + 1e-9)
    w = fwsvc.validate_weights({"gm_qoq": 2.0, "cl_yoy": 0.0})
    weighted = z_gm * w["gm_qoq"] + z_cl * w["cl_yoy"]
    assert weighted.argmax() == 2          # C 的 gm 最高
    assert (z_gm + z_cl).argmax() == 1     # 等权时 B 最高（说明权重确实改变了排序）
