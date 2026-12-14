"""三件套单点配置（方向过滤 + 环境闸门 + 退出规则）—— 2026-09-11 接入立。

职责：把三件套接入所需的全部可调参数收拢到这一处，三入口（screener/morning/tail）
+ 影子模式 + shadow_report 脚本共用同一份常量，改参数只动这一个文件。

参数锁档依据（DSH 02:05 下发，覆盖「候选 H10/−2%~−3%」旧表）：
  - 🔴 H10/−2% 已证伪：胜率仅 28.9%（盈亏比 4.84 好看但胜率崩塌），**不达标**。
  - 可行窗口 = 止损 −5%~−10%；选档必须三条件同时满足（逐笔胜率/盈亏比/E(R)），
    禁止只挑盈亏比最大格。
  - 🔒 最终锁档（valid 段 2025-07~2026-09，gated 28 期，cap=0.80、含 0.2% 成本、闸门 strict）：
      短线 short：hold=3 天、stop=−10%（胜率 47.9% 差 2.1pp 未达 ≥50% —— 照配，但标注「短线未达标，待质量因子补」）
      波段 mid ：hold=5 天、stop=−8%（✅ 47.5%/1.78/+1.23% 三条件全过）
      长线 long：hold=10 天、stop=−5%（✅ 43.0%/2.01/+1.33% 三条件全过）

⚠️ 与 exit_rules.LINE_STOP 的差异：LINE_STOP 的 short 仍是 −8%（DSH 纯函数模块，
本文件**不修改**它、也不改它的单测），生产接入的 short 止损按锁档表写死为 −10%。
"""
from __future__ import annotations

# ───────────────────────── 方向过滤 ─────────────────────────
DIR_WEIGHT = 0.30            # 方向软加权强度：score_adj = score − w·z(turn_proxy)
DIR_FILTER_PCT = 0.80        # 横截面分位上限：dir_pct > 0.80（最高量能 20%）剔除
# 🔴 先影子后切换开关：False=只落影子表、对外输出不变；True=用过滤后 kept 替换对外输出。
#    切换前须待 shadow_report 累积 ≥10 交易日对比，由 DSH 拍板再翻 True。
DIR_FILTER_ACTIVE = False

# ─────────────── 环境闸门 × 策略方向（**成对配置**，禁止拆成全局开关）───────────────
# 依据（DSH 2026-09-11 02:35 亲验 · line_progress_v2 环境四态分层，E(R)%/笔）：
#   现行策略 = **追涨/动量型**：冰点期最优（short +0.32 / mid +0.65）、高潮期最差（三线 −1.10~−1.96）；
#   而 DSH 回测的「冰点/退潮不出手」结论是**绑在低量能反转方向**上的 → 两者方向相反。
#   ⇒ 单给「冰点空仓」这类全局开关会**砍掉现行策略最好的环境**，故闸门必须与方向成对声明。
GATE_PROFILES = {
    # 低量能/反转方向：冰点、退潮停手
    "lowturn": {
        "direction": "lowturn",
        "stopped_states": ("冰点", "退潮"),
        "legacy_mode": "strict",   # 等价于旧 ENV_GATE_MODE="strict"
        "note": "低量能方向：冰点/退潮不出手（回测口径）",
    },
    # 追涨/动量方向：**仅高潮期**降仓/停手——冰点反而是其最优环境，不得空仓（现行生产策略属此类）
    "momentum": {
        "direction": "momentum",
        "stopped_states": ("高潮",),
        # get_market_state 的 mode 枚举只有 strict/ice_only/off，表达不了「仅高潮停手」
        # → 该档案不靠 mode 接口判闸门，改由 stopped_states 直接判（见 in_gate_stopped）
        "legacy_mode": "off",
        "note": "追涨/动量方向：高潮期降仓/停手；冰点期为其最优环境",
    },
}

# 🔴 当前生效档案（= 当前策略方向）。**换方向必须同时改这一行**，二者成对、不可拆。
GATE_PROFILE = "momentum"

# 🔴 闸门「先影子、后拦截」开关（2026-09-11 P0 单立）：
#    True （默认）= 只把判定落 `regime_gate_shadow` 表，**不改任何选股结果**；
#    False        = 真拦截（命中停手态则丢弃候选）——须等影子累积 ≥1 周对照 + DSH/老大拍板。
#    自检见 `regime_gate.profile_direction_conflict()`：档案方向与 DIR_FILTER_ACTIVE 错配会砍错环境。
#
# ✅ 2026-09-18 14:5x 切真（DSH 单 `20260918-1450-…regime-gate-switch-on.md`，老大亲批
#    「切：打开现成 momentum 档」）→ True 改 False。档位 GATE_PROFILE 保持 momentum 不动。
#    🔴 单改本行**不产生拦截效果** —— 真拦截还要求调用方消费 `blocked`，见
#    `shadow_service.apply_direction_shadow()` 内的 `if not GATE_SHADOW and verdict["blocked"]`。
#    回退一行：把本行改回 `GATE_SHADOW = True` 即回到「只记影子、不改输出」。
GATE_SHADOW = False


def gate_profile(name: str | None = None) -> dict:
    """取闸门档案（未知档案回退当前 GATE_PROFILE）。"""
    return GATE_PROFILES.get(name or GATE_PROFILE, GATE_PROFILES[GATE_PROFILE])


def in_gate_stopped(state: str | None, name: str | None = None) -> bool:
    """当前环境态是否落在该档案的「停手态」内（None/未知态 → False，保守放行）。"""
    if not state:
        return False
    return state in gate_profile(name)["stopped_states"]


# 向后兼容：影子链路（shadow_service:87）仍读该常量取 mode。
# ✅ 2026-09-11 08:1x DSH 收件巡检 轮次 1 批语「四-1」：影子链路 mode 从 strict 切 momentum 档案（→"off"）。
#    归因裁定：`Dispatch-Queue/20260911-0125-...md` 21:12 收件员裁定取 (B)——授权出处 = 收件巡检轮次 1（非 16:00 P0 单）。
#    依据：strict = 冰点/退潮空仓，对现行动量策略是错的（会砍掉其最优环境：冰点 short +0.32/mid +0.65）。
#    边界：仅影子/测试链路生效；生产库只读；切换后贴 diff + 自测（见本轮回执）。
ENV_GATE_MODE = gate_profile()["legacy_mode"]   # momentum 档案 → "off"

# ───────────────────────── 退出规则（分线锁档） ─────────────────────────
HOLD_DAYS = {"short": 3, "mid": 5, "long": 10}   # 分线持有天数（锁档）
STOP_PCT = {"short": -0.10, "mid": -0.08, "long": -0.05}  # 分线固定止损（锁档）

# 复合周期 → 三线映射（保守归并）：
#   short_mid（短线/波段，tail 在此）归 mid；mid_long（波段/长线）归 long。
#   与 trading_style.TRADING_STYLES 的分组一致（tail 在 mid、microdragon 在 long）。
HORIZON_TO_LINE = {
    "short": "short",
    "short_mid": "mid",
    "mid": "mid",
    "mid_long": "long",
    "long": "long",
}


def stop_for_line(line: str) -> float:
    """分线止损（未知线回退 mid）。"""
    return STOP_PCT.get(line, STOP_PCT["mid"])


def hold_for_line(line: str) -> int:
    """分线持有天数（未知线回退 mid）。"""
    return HOLD_DAYS.get(line, HOLD_DAYS["mid"])


def stop_for_strategy(strategy_type: str) -> float:
    """策略 → 分线止损（morning→short、tail→mid、screener_* 按 horizon 映射）。

    用 trading_style.horizon_of 查周期，再经 HORIZON_TO_LINE 归一成三线。
    """
    from app.services.contracts.trading_contracts import horizon_of  # P1-a: 只依赖契约层

    return stop_for_line(HORIZON_TO_LINE.get(horizon_of(strategy_type), "mid"))


def hold_for_strategy(strategy_type: str) -> int:
    """策略 → 分线持有天数。"""
    from app.services.contracts.trading_contracts import horizon_of  # P1-a: 只依赖契约层

    return hold_for_line(HORIZON_TO_LINE.get(horizon_of(strategy_type), "mid"))
