# -*- coding: utf-8 -*-
"""因子权重服务（A2 预埋 · 2026-12-16）。

现状：`winning_pick_service.compute_winning_picks` 用等权组合 `z_gm + z_cl`。
本模块提供**版本化的激活权重**读取：表 `factor_weight` 无激活行 ⇒ 默认
`{"gm_qoq": 1.0, "cl_yoy": 1.0}` ⇒ 与旧实现逐值一致（零行为变化）。
以后做「真实胜率反调因子权重」只需 `set_active_weights()` 写新版本；
本轮**不做**自动调权（样本 0/44 未满 60 日，2027-01 再评估）。

约定（2026-10-19 决策件红线）：模型建议不得直接改权重；本模块只提供人工/程序显式写入。
"""
from __future__ import annotations

import datetime as dt
import math

from app.core.logging import get_logger

logger = get_logger("factor_weight", "calc")

# 因子名口径：gm_qoq = 毛利率环比；cl_yoy = 合同负债同比
FACTORS = ("gm_qoq", "cl_yoy")
DEFAULT_WEIGHTS: dict[str, float] = {"gm_qoq": 1.0, "cl_yoy": 1.0}


def validate_weights(weights: dict) -> dict[str, float]:
    """校验并归一化权重：必须含全部因子、有限、非负、不能全 0。非法 ⇒ ValueError。"""
    if not isinstance(weights, dict):
        raise ValueError("权重必须是 dict")
    out: dict[str, float] = {}
    for f in FACTORS:
        if f not in weights:
            raise ValueError(f"缺少因子权重: {f}")
        try:
            w = float(weights[f])
        except (TypeError, ValueError):
            raise ValueError(f"因子 {f} 权重不是数字: {weights[f]!r}") from None
        if not math.isfinite(w) or w < 0:
            raise ValueError(f"因子 {f} 权重非法（需有限且 ≥0）: {w!r}")
        out[f] = w
    if sum(out.values()) <= 0:
        raise ValueError("权重不能全为 0")
    return out


def get_active_weights(db=None, as_of: str | None = None) -> dict[str, float]:
    """当前激活的因子权重；无激活行/数据异常 ⇒ 默认等权（与旧实现逐值一致）。"""
    own = db is None
    if own:
        from app.core.database import SessionLocal

        db = SessionLocal()
    try:
        from app.models.factor_weight import FactorWeight

        q = db.query(FactorWeight).filter(FactorWeight.is_active.is_(True))
        if as_of:
            q = q.filter(FactorWeight.effective_date <= as_of)
        rows = q.all()
        if not rows:
            return dict(DEFAULT_WEIGHTS)
        latest = max(rows, key=lambda r: (r.effective_date or "", r.id or 0))
        same = [r for r in rows if r.version == latest.version]
        w = {r.factor_name: r.weight for r in same}
        return validate_weights(w)
    except Exception as exc:  # noqa: BLE001  权重异常不得打穿选股：回退默认等权
        logger.warning("读取因子权重失败，回退默认等权: %s", exc)
        return dict(DEFAULT_WEIGHTS)
    finally:
        if own:
            db.close()


def set_active_weights(db, weights: dict, version: str, effective_date: str,
                       source: str = "manual", rollback_of: str = "") -> str:
    """写入新激活版本（旧激活行全部停用）。返回版本号。"""
    from app.models.factor_weight import FactorWeight

    w = validate_weights(weights)
    if not version:
        raise ValueError("version 不能为空")
    effective_date = effective_date or dt.date.today().isoformat()
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.query(FactorWeight).filter(FactorWeight.is_active.is_(True)).update({FactorWeight.is_active: False})
    for f in FACTORS:
        db.add(FactorWeight(version=version, factor_name=f, weight=w[f],
                            effective_date=effective_date, is_active=True,
                            source=source, rollback_of=rollback_of, created_at=now))
    db.commit()
    return version
