"""三线/周期的**契约层**（纯常量 + 纯函数，不碰 DB、不碰全局状态）。

2026-11-28 P1-a 从 `trading_style.py` 下沉而来，目的：打断 services 的 12 模块循环依赖。
`trading_style.py` 仍 re-export 这里的一切（`from app.services.trading_style import X` 全部照旧可用），
所以**对外接口零变化**；变化只在依赖方向：`three_piece_config` / `oos_split` / `backtest_framework`
改为只依赖本模块。

⚠️ 口径说明（判据 v2、整体口径 vs 三线口径的分叉理由）仍保留在 `trading_style.py` 的注释里，
本文件只留必要摘要，避免两处各说一套。
"""
import logging

logger = logging.getLogger(__name__)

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


_UNREGISTERED_WARNED: set = set()   # 未注册名只告警一次，避免刷屏


def horizon_of(strategy_type: str) -> str:
    """策略所属周期（未知策略默认波段）。

    🔴 **裸名归一**（2026-09-13 DSH 立 · 减法专项）：
    `watch_pick.source` 存的是**裸名**（`momentum_limit`），而本表的键是**带前缀**的
    （`watch_momentum_limit`）—— 历史上任何把裸名直接喂进来的调用方都会**静默拿到 `mid`**
    （不报错、不告警），实测 7 类 watch 策略里**错 5 类**。这里统一补 `watch_` 前缀重查，
    把"静默错档"变成"要么算对、要么响亮地告警"。

    ⚠️ **行为声明（已全量排查）**：本归一**不改变任何现有调用方的结果** ——
    全仓 15 个调用点的实参**全部**来自 DB 的 `strategy_type` 列（逐行实测无裸名）或常量字面量。
    未注册名（如 `screener_custom`、`morning_dim:*`）仍按原语义回退 `mid`，**只告警一次**。
    """
    if strategy_type in STRATEGY_HORIZON:
        return STRATEGY_HORIZON[strategy_type]
    if strategy_type:   # 裸名归一：source(`momentum_limit`) → 真源键(`watch_momentum_limit`)
        prefixed = f"watch_{strategy_type}"
        if prefixed in STRATEGY_HORIZON:
            return STRATEGY_HORIZON[prefixed]
    if strategy_type not in _UNREGISTERED_WARNED:
        _UNREGISTERED_WARNED.add(strategy_type)
        logger.warning("horizon_of: 未注册策略名 %r → 回退 'mid'（需补 STRATEGY_HORIZON 或传真源键）",
                       strategy_type)
    return "mid"


def eval_window(strategy_type: str) -> dict:
    """按策略周期返回评估窗口元数据（胜率字段/达标字段/达标阈值）。"""
    h = horizon_of(strategy_type)
    return HORIZON_META[h]


LINE_TARGETS = {
    "short": {"win_rate_target": None, "payoff_target": 1.5, "gate": "strict",
              "criteria": "gate_strict + 盈亏比>1.5 + E(R)>0"},
    "mid":   {"win_rate_target": 0.45, "payoff_target": 1.5, "gate": None,
              "criteria": "胜率≥45% + 盈亏比>1.5 + E(R)>0"},
    "long":  {"win_rate_target": 0.40, "payoff_target": 1.5, "gate": None,
              "criteria": "胜率≥40% + 盈亏比>1.5 + E(R)>0"},
}
ER_TARGET = 0.0  # E(R) > 0 为正期望
CRITERIA_VERSION = "v2"  # 2026-09-11 老大拍板（短线去胜率门槛，改绑 strict 闸门）


EVOLUTION_TARGETS = {
    "win_rate": 55.0,      # ⚠️ 旧绝对门（3日胜率），2026-10-14 拍板改用「必胜严格度 B」取代
    "hit_rate": 40.0,      # ⚠️ 旧达标率（pct_3d>=3%），改用「小赚也是赚（pct>0）」取代
    "near_win_rate": 45.0,  # ⚠️ 旧接近达标下沿，随 55 门一并废弃
    "near_hit_rate": 25.0,  # ⚠️ 旧接近达标下沿，随 40 线一并废弃
    # ── 必胜严格度 B（2026-10-14 老大拍板「全部按推荐」）──
    # 判据：正收益（pct>0，小赚也是赚）且 跑赢市场基准（lift = win_rate - 市场基准正收益率 > 0）。
    # 旧 55/40 绝对门已证伪（46h 证伪链：市场基准 3 日胜率 42%，55% = +13pp alpha，IR≤0.14 不可达）。
    # 判档逻辑切换（evolution_service._skill_status_weight 接入 market_win）待落地。
    "win_benchmark": None,   # 市场基准正收益率（%），由 master_strategy_service._market_win_3d 动态提供
    "lift_threshold": 0.0,   # lift > 0 即「跑赢基准」= 必胜
    "caliber": "overall_evolution",
    "caliber_note": "必胜严格度 B：正收益(pct>0)+跑赢基准(lift>0)，替代旧的 55/40 绝对门",
}


def line_target(line: str) -> dict:
    """线的达标常量（未知线回退波段口径）。"""
    return LINE_TARGETS.get(line, LINE_TARGETS["mid"])
