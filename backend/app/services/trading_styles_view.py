"""炒股类型展示层：类型 → 策略组合 + 进化权重（供 API 展示）。

2026-11-28 P1-c：从 `trading_style.py` 迁出。原因：它要 `get_strategy_weight()`
（依赖 DB 与其他服务），把这条依赖留在 `trading_style` 里会让契约层反过来依赖业务层，
是 7 模块循环依赖的关键边之一。迁出后 `trading_style` 变成**零服务依赖的纯契约导出模块**。
"""
from __future__ import annotations

from app.services.contracts.trading_contracts import TRADING_STYLES


def trading_styles_with_weights() -> list[dict]:
    """炒股类型 → 策略组合 + 各自权重（供前端/复盘展示，联动进化权重）。"""
    from app.services.market_environment_service import get_market_environment
    from app.services.master_strategy_service import get_strategy_weight

    env = "全部"
    try:
        env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        pass

    out = []
    for style, meta in TRADING_STYLES.items():
        items = []
        for st in meta["strategies"]:
            try:
                w = get_strategy_weight(environment=env, strategy_type=st)
            except Exception:  # noqa: BLE001
                w = 1.0
            items.append({"strategy_type": st, "weight": w})
        items.sort(key=lambda x: -x["weight"])
        out.append({"key": style, "label": meta["label"], "desc": meta["desc"], "strategies": items})
    return out
