"""炒股类型与策略周期体系：短线 / 波段 / 长线 各自评估与进化。

核心原则：策略因子所选股票对应不同持仓周期，进化评估窗口必须与之匹配——
- 短线策略（1-5 日）用 1/3 日表现评估（3 日达标线）
- 波段策略（10-60 日）用 3/5 日表现评估（5 日达标线稍宽）
- 长线策略（1-3 月+）用 5 日表现评估（5 日达标线更高，避免 3 日噪声误判）
当前实现统一用 pct_3d 评估所有策略，长线策略的 3 日波动不代表其真实能力，
会被误判强化/淘汰。本模块提供周期元数据与炒股类型组合，供进化与展示使用。
"""

# 周期 → 评估元数据（eval_field: 胜率窗口；hit_field: 达标率窗口；hit_threshold: 达标涨幅）
HORIZON_META = {
    "short":     {"label": "短线",     "eval_field": "pct_1d", "hit_field": "pct_3d", "hit_threshold": 3.0},
    "short_mid": {"label": "短线/波段", "eval_field": "pct_3d", "hit_field": "pct_3d", "hit_threshold": 3.0},
    "mid":       {"label": "波段",     "eval_field": "pct_5d", "hit_field": "pct_5d", "hit_threshold": 4.0},
    "mid_long":  {"label": "波段/长线", "eval_field": "pct_5d", "hit_field": "pct_5d", "hit_threshold": 4.0},
    "long":      {"label": "长线",     "eval_field": "pct_5d", "hit_field": "pct_5d", "hit_threshold": 5.0},
}

# 策略（中枢 strategy_type）→ 周期
STRATEGY_HORIZON = {
    # 选股器 8 策略
    "screener_breakout": "short_mid",
    "screener_pullback": "mid",
    "screener_bottom_reversal": "mid_long",
    "screener_trend_follow": "mid",
    "screener_oversold_bounce": "short",
    "screener_value_pick": "long",
    "screener_quality_growth": "mid_long",
    "screener_momentum_mid": "mid",
    # 功能板块
    "morning": "short",
    "tail": "short_mid",
    "microdragon": "mid_long",
    "industry": "mid",
    "build_candidate": "mid",
    "watch_trend_breakout": "short_mid",
    "watch_trend_pullback": "mid",
    "watch_trend_follow": "mid",
    "watch_reversal_bottom": "mid_long",
    "watch_reversal_oversold": "short",
    "watch_momentum_limit": "short",
    "watch_momentum_strong": "short_mid",
}

# 炒股类型 → 推荐策略组合（对应不同炒股人群）
TRADING_STYLES = {
    "short": {
        "label": "⚡ 短线客",
        "desc": "快进快出（1-5 日）：竞价/超卖/动量博弈，严格止损不过度持股",
        "strategies": ["morning", "screener_oversold_bounce", "screener_breakout",
                       "screener_momentum_mid", "watch_reversal_oversold"],
    },
    "mid": {
        "label": "📈 波段客",
        "desc": "趋势持有（10-60 日）：回踩/趋势/尾盘布局，破位离场",
        "strategies": ["tail", "screener_pullback", "screener_trend_follow",
                       "screener_momentum_mid", "screener_quality_growth"],
    },
    "long": {
        "label": "🏦 长线客",
        "desc": "价值/成长（1-3 月+）：低估值高质量，业绩驱动耐心持有",
        "strategies": ["screener_value_pick", "screener_quality_growth",
                       "screener_bottom_reversal", "industry", "microdragon"],
    },
}


def horizon_of(strategy_type: str) -> str:
    """策略所属周期（未知策略默认波段）。"""
    return STRATEGY_HORIZON.get(strategy_type, "mid")


def eval_window(strategy_type: str) -> dict:
    """按策略周期返回评估窗口元数据（胜率字段/达标字段/达标阈值）。"""
    h = horizon_of(strategy_type)
    return HORIZON_META[h]


def get_field_value(record, field: str):
    """从记录取 pct_1d/3d/5d 字段值（字段不存在返回 None）。"""
    if not hasattr(record, field):
        return None
    return getattr(record, field)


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
