"""炒股类型与策略周期体系：短线 / 波段 / 长线 各自评估与进化。

核心原则：策略因子所选股票对应不同持仓周期，进化评估窗口必须与之匹配——
- 短线策略（1-5 日）用 1/3 日表现评估（3 日达标线）
- 波段策略（10-60 日）用 3/5 日表现评估（5 日达标线稍宽）
- 长线策略（1-3 月+）用 5 日表现评估（5 日达标线更高，避免 3 日噪声误判）
当前实现统一用 pct_3d 评估所有策略，长线策略的 3 日波动不代表其真实能力，
会被误判强化/淘汰。本模块提供周期元数据与炒股类型组合，供进化与展示使用。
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


def get_field_value(record, field: str):
    """从记录取 pct_1d/3d/5d 字段值（字段不存在返回 None）。"""
    if not hasattr(record, field):
        return None
    return getattr(record, field)


# 三线达标线（**判据 v2**，2026-09-11 老大拍板「改判据不改策略」）：
#
# v1（2026-09-01 定稿）：每条线同时满足 ①胜率达标 ②盈亏比>1.5 ③E(R)>0，三线全过 = 整体达标。
# v2（2026-09-11 变更，**仅短线线**）：短线**取消「胜率≥50%」门槛**，改绑 **strict 环境闸门**
#   （剔冰点+退潮）+ 盈亏比>1.5 + E(R)>0。波段/长线维持 v1 不变。
#
# 变更依据（Claude Code 交付 `Pending-Review/2026-09-11-shortline-ab-claude.md`，
# DSH 亲跑 `scripts/claude_shortline_baseline_check.py` **逐位复现**基线）：
#   - 短线「现状(全时段)」valid 逐笔胜率**本就 51.5%（已过 50%）**，真正卡点是**盈亏比 1.48 vs 门槛 1.5（差 0.02）**；
#   - (a) 冰点收窄：胜率 58.6% 但只 11 期/220 笔（<15 期红线），换预热窗口 E(R) 由 +1.107% **翻成 −0.372%**；
#   - (b) 质量/低波过滤：与「最低换手」选股位**正交**（重合度诊断：越严越差），质量口径 E(R) 单调降、低波抬胜率但盈亏比崩到 1.03；
#   - **strict 闸门 valid = 47.9% / 1.85 / E(R) +1.130% / 回撤 −6.2%** —— 三条路里 E(R) 最高、回撤最小、样本最扎实（28 期）；
#   - 机理：冰点「高胜率薄利」(盈亏比 1.16) 与高潮「低胜率厚利」(2.03) 对冲 —— **按胜率挑环境 = 主动挑走盈亏比最差的一端**，
#     即「高胜率是盈亏比的因，把因当目标是判据设计错误」。
#
# ⚠️ 分线取值，严禁混用（9-01 DSH 曾误用短线 50% 判波段 47%——豆包按 45% 纠正）。
# ⚠️ `win_rate_target=None` 表示**该线不设胜率门槛**：`evaluate_line` 会把胜率项从条件里剔除（总条件数变 2）。
#    下游（仪表盘/评分器）必须按 `conditions_total` 渲染，**不要硬编码 /3**。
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

# ---------------------------------------------------------------- 整体口径（非三线口径）
# 真源唯一定义处。**与上面 LINE_TARGETS 不同源、不可混用**（2026-10-02 口径分叉台账 D3）：
#   三线口径 = 分线取值，各线用自己的评估窗口（短线 pct_1d / 波段·长线 pct_5d），
#              且含「盈亏比 > 1.5」与「E(R) > 0」两项 —— 见 LINE_TARGETS / evaluate_line。
#   整体口径 = **全池** StrategyEvolution 记录（不分线、不分窗口）的「3 日胜率」与
#              「3 日达标率（pct_3d >= 3%）」两条比例线，**不含盈亏比 / E(R)**。
# 为什么不能统一：两者度的不是同一个东西 ——
#   ① 统计范围不同（全池 vs 分线）；② 评估窗口不同（一律 3 日 vs 各线自有窗口）；
#   ③ 同一个 40 语义相反（整体 = 达标率 hit_rate；三线 long = 胜率 win_rate），数值相等纯属巧合。
#   把 0.45（三线·波段**胜率**）搬到整体**胜率**条上属于口径张冠李戴。
# 为什么它仍然"活着"（不是可删的遗留）：这两条线同时是**进化强化权重判定线** ——
#   evolution_service._write_skill() 按 `>=55 且 >=40` 判「强化」(weight 1.3)，
#   按 `>=45` 判「稳定」(1.0)。_goal_progress 展示的正是这套判定的进度条，
#   改数字会让进度条描述一条**没有任何代码在执行**的线。
# 消费方：master_strategy_service._goal_progress（仪表盘 / 复盘推送）、
#         evolution_service._write_skill（进化权重）。改这里必须两处一起生效。
# ponytail: evolution_service._write_skill 仍在硬编码 55/40（本轮派单未点名该文件，未动）；
#           待 DSH 裁定后改为引用本常量，否则两处仍可能各自漂移。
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


def evaluate_line(line: str, win_rate: float | None, payoff: float | None,
                  avg_ret: float | None) -> dict:
    """按三线达标口径（v2）评估一项：胜率* / 盈亏比 / E(R)。

    win_rate/payoff 可传小数（0~1）或百分数（>1 视为百分数）；avg_ret 传百分数（>0 即 E(R)>0）。
    None 值按未达标处理（宁缺毋滥）。

    **v2 关键语义**：`win_rate_target is None` 的线（当前 = 短线）**不设胜率门槛** ——
    胜率项返回 `None` 并被**排除在条件总数之外**（`conditions_total` = 2），
    下游一律用 `passed/conditions_total` 渲染，`win_rate_required=False` 可作 UI 文案依据。
    """
    t = line_target(line)
    wr_required = t.get("win_rate_target") is not None

    def _frac(v: float | None) -> float | None:
        # 仅胜率用：>1 视为百分数（58 → 0.58）
        return (v / 100.0) if (v is not None and v > 1.0) else v

    wr = _frac(win_rate)
    pf = payoff  # 盈亏比是比值口径（1.31 = 赚1.31亏1），不做百分数换算
    win_rate_ok = (wr is not None and wr >= t["win_rate_target"]) if wr_required else None
    payoff_ok = pf is not None and pf > t["payoff_target"]
    er_ok = avg_ret is not None and avg_ret > ER_TARGET
    conds = [c for c in (win_rate_ok, payoff_ok, er_ok) if c is not None]
    passed = sum(1 for c in conds if c)
    total = len(conds)
    return {
        "line": line,
        "criteria_version": CRITERIA_VERSION,
        "criteria": t.get("criteria"),
        "gate": t.get("gate"),
        "win_rate_required": wr_required,
        "win_rate_target": (round(t["win_rate_target"] * 100, 1) if wr_required else None),
        "payoff_target": t["payoff_target"],
        "er_target": ER_TARGET,
        "win_rate_ok": win_rate_ok,
        "payoff_ok": payoff_ok,
        "er_ok": er_ok,
        "passed": passed,
        "conditions_total": total,
        "all_passed": total > 0 and passed == total,
    }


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
