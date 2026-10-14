"""仓位管理引擎：凯利公式 + 风控铁律。

核心思想（顶尖交易员风控体系）：
- 凯利公式：f* = (p*b - q) / b，其中 p=胜率，q=1-p，b=盈亏比（平均盈利/平均亏损）
- 实际仓位 = 凯利仓位 × 保守系数（0.5 半凯利，避免凯利公式高估风险）
- 1% 铁律：单笔最大亏损不超过总资金的 1%
- 单票上限：单只股票仓位不超过 30%（分散风险）

输出：建议仓位百分比 + 理由。
"""
from app.core.logging import get_logger

logger = get_logger("position", "calc")

# 保守系数：半凯利（凯利公式对胜率/盈亏比估计误差敏感，半凯利更稳健）
HALF_KELLY = 0.5
# 单票仓位上限
MAX_SINGLE_POSITION = 0.30
# 单笔最大亏损（1% 铁律）
MAX_LOSS_PER_TRADE = 0.01
# 无历史数据时的默认仓位（保守）
DEFAULT_POSITION = 0.15


def kelly_fraction(win_rate: float, avg_win: float, avg_loss: float) -> float:
    """凯利公式：f* = (p*b - q) / b。

    win_rate: 胜率（0~1）
    avg_win: 平均盈利%（正数，如 5.0）
    avg_loss: 平均亏损%（正数，如 3.0）
    返回最优仓位比例（可为负=不应下注）。
    """
    if avg_win <= 0 or avg_loss <= 0:
        return 0.0
    b = avg_win / avg_loss  # 盈亏比
    p = max(0.0, min(1.0, win_rate))
    q = 1 - p
    f = (p * b - q) / b
    return f


def suggest_position(
    win_rate: float | None,
    avg_win: float | None,
    avg_loss: float | None,
    samples: int = 0,
    emotion_score: float | None = None,
    emotion_phase: str | None = None,
    market_vol: float | None = None,
    pct_chg: float | None = None,
    limit_pct: float = 10.0,
) -> dict:
    """给出建议仓位（百分比）。

    输入：
    - win_rate/avg_win/avg_loss：策略历史胜率与盈亏比（无数据则 None）
    - samples：样本数（决定置信度）
    - emotion_score/emotion_phase：市场情绪（用于仓位调节乘数）
    - market_vol：市场 20 日已实现波动率%（D8③ 波动率目标乘数，波动大自动降仓）
    - pct_chg / limit_pct：现价涨幅与涨跌停幅度（D8③ T+1 流动性约束：接近涨停买不进）
      说明（Claude 审查 #1 处置，2026-08-30）：当前调用方 tail_service 的候选快照
      已有 MAX_PCT=8.5 上限过滤（tail_service.py），天然排除接近涨停的标的，故未传
      pct_chg；该参数保留供未来打板/微龙类调用方（无 8.5% 过滤的场景）接入使用。

    逻辑：
    1. 无数据 → 默认保守仓位 15%
    2. 有数据 → 半凯利公式计算
    3. 情绪调节：高潮/回暖 ×1.2，震荡 ×1.0，退潮 ×0.5，冰点 ×0（空仓）
    4. 波动率目标：仓位 × min(1, 目标2%/实际波动)（波动大自动收敛，亏钱轻仓）
    5. T+1 约束：接近涨停 → 提示可能买不进，仓位减半（保守）
    6. 上限：单票 ≤30%
    """
    # 1. 基础仓位
    if win_rate is None or avg_win is None or avg_loss is None or samples < 5:
        base = DEFAULT_POSITION
        method = "无历史数据，默认保守仓位"
    else:
        f = kelly_fraction(win_rate, avg_win, avg_loss)
        if f <= 0:
            base = 0.0
            method = f"凯利仓位为负（胜率{win_rate*100:.0f}%×盈亏比{avg_win/avg_loss:.2f}），建议空仓"
        else:
            base = f * HALF_KELLY
            method = f"半凯利：胜率{win_rate*100:.0f}% × 盈亏比{avg_win/avg_loss:.2f} = 凯利{round(f*100,1)}% × 0.5"

    # 2. 情绪调节
    emo_mult = 1.0
    emo_note = ""
    if emotion_phase == "退潮":
        emo_mult = 0.5
        emo_note = "情绪退潮，仓位减半"
    elif emotion_phase == "冰点":
        emo_mult = 0.0
        emo_note = "情绪冰点，建议空仓"
    elif emotion_phase == "高潮":
        emo_mult = 1.2
        emo_note = "情绪高潮，可适度加仓"
    elif emotion_phase in ("复苏", "回暖"):  # 「复苏」= regime 权威四态，「回暖」= emotion 旧词，语义一致
        emo_mult = 1.0
        emo_note = "情绪复苏，正常仓位"

    # 3. 波动率目标乘数（D8③）：波动大 → 自动收敛（Moreira & Muir 2017；A股下行波动管理实证）
    VOL_TARGET = 2.0  # 目标日波动 2%
    vol_mult = 1.0
    vol_note = ""
    if market_vol is not None and market_vol > 0:
        vol_mult = min(1.0, VOL_TARGET / max(market_vol, VOL_TARGET))
        if vol_mult < 0.999:
            vol_note = f"市场20日波动{market_vol:.1f}%高于目标{VOL_TARGET:.0f}%，仓位×{vol_mult:.2f}（波动率目标）"

    position = base * emo_mult * vol_mult

    # 4. T+1 流动性约束（D8③）：接近涨停买不进 → 提示 + 仓位减半（保守）
    t1_note = ""
    if pct_chg is not None and limit_pct and pct_chg >= limit_pct - 0.5:
        t1_note = f"现价{pct_chg:+.1f}%接近涨停({limit_pct:.0f}%)，可能买不进（T+1流动性约束），仓位减半"
        position *= 0.5

    # 5. 上限约束
    cap_note = ""
    if position > MAX_SINGLE_POSITION:
        position = MAX_SINGLE_POSITION
        cap_note = "受单票30%上限约束"  # Claude 审查 #5：文案不挂情绪备注（语义错位）

    position_pct = round(position * 100, 1)

    # 6. 生成建议
    if position_pct <= 0:
        suggestion = "空仓"
    elif position_pct < 10:
        suggestion = "轻仓试探"
    elif position_pct < 20:
        suggestion = "中等仓位"
    elif position_pct < 30:
        suggestion = "较重仓位"
    else:
        suggestion = "重仓"

    return {
        "position_pct": position_pct,
        "suggestion": suggestion,
        "method": method,
        "emotion_note": emo_note,
        "vol_note": vol_note,
        "t1_note": t1_note,
        "cap_note": cap_note,
        "max_loss_note": f"单笔最大亏损控制在本金的 {MAX_LOSS_PER_TRADE*100:.0f}%（1%铁律）",
    }
