"""ETF 炒作甄别模块：识别情绪炒作标的（防"卖情绪"）。

甄别维度（触发任一即降级/标记）：
- 场内：
  1. 溢价率 > 2%      → 情绪溢价（市场抢筹炒作）
  2. 换手率 > 15%     → 短线炒作活跃
  3. 规模 < 20亿 且 1月动量 > 30%  → 小盘暴涨（典型游资炒作）
  4. 成交额 > 100亿 但 规模 < 30亿  → 换手爆量（疑似对倒/炒作）
- 场外：
  5. 1月动量 > 30% 且 6月/1年动量为负  → 短长背离（情绪脉冲，无业绩支撑）

输出：pump_level ∈ {normal, watch, pump}
- normal: 正常（优质候选）
- watch:  关注（有炒作迹象，需谨慎）
- pump:   炒作预警（应规避）
"""
from __future__ import annotations


def detect_pump(item: dict) -> dict:
    """检测单只 ETF 炒作状态。item 需含相关字段（缺失字段跳过该维度）。"""
    level = "normal"
    reasons: list[str] = []
    score = 0  # 炒作分

    is_on = item.get("type") == "场内"

    # 1. 场内溢价率
    if is_on:
        premium = item.get("premium_rate")
        if premium is not None:
            if premium > 3:
                score += 3
                reasons.append(f"溢价{premium:.2f}%（情绪抢筹）")
            elif premium > 2:
                score += 2
                reasons.append(f"溢价{premium:.2f}%偏高")

    # 2. 场内换手率
    if is_on:
        turnover = item.get("turnover_rate")
        if turnover is not None:
            if turnover > 25:
                score += 3
                reasons.append(f"换手{turnover:.0f}%（短线爆炒）")
            elif turnover > 15:
                score += 2
                reasons.append(f"换手{turnover:.0f}%（交投过热）")

    # 3. 小规模 + 短期暴涨（典型游资炒作）
    mv = item.get("total_mv")
    ret_1m = item.get("ret_1m")
    if mv is not None and ret_1m is not None:
        if mv < 20e8 and ret_1m > 30:
            score += 3
            reasons.append(f"规模{mv/1e8:.0f}亿但1月涨{ret_1m:.0f}%（小盘爆炒）")
        elif mv < 50e8 and ret_1m > 40:
            score += 2
            reasons.append("小盘短期暴涨")

    # 4. 成交额爆量 vs 规模（疑似对倒）
    amount = item.get("amount")
    if is_on and amount is not None and mv is not None:
        if amount > 100e8 and mv < 30e8:
            score += 2
            reasons.append(f"成交{amount/1e8:.0f}亿但规模仅{mv/1e8:.0f}亿（换手爆量）")

    # 5. 场外短长背离（情绪脉冲）
    if not is_on:
        ret_6m = item.get("ret_6m")
        ret_1y = item.get("ret_1y")
        if ret_1m is not None and ret_6m is not None and ret_1y is not None:
            if ret_1m > 30 and (ret_6m < 0 or ret_1y < 0):
                score += 3
                reasons.append(f"1月涨{ret_1m:.0f}%但6月/1年走弱（情绪脉冲）")

    # 等级判定
    if score >= 3:
        level = "pump"
    elif score >= 1:
        level = "watch"

    return {
        "pump_level": level,
        "pump_score": score,
        "pump_reasons": reasons[:3],
    }


def pump_label(level: str) -> str:
    return {"normal": "正常", "watch": "关注", "pump": "炒作预警"}.get(level, level)
