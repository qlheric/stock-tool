"""深度精选引擎：对选股工具初选结果进行二次筛选（≤10 只）。

思路：初选（单条件/竞价因子）→ 精选（系统最强综合评估）：
1. 六维信号融合分（技术/资金/基本面/资讯/衍生品/外围）——最强综合
2. 趋势共振星级（主升共振★5 等）——方向确认
3. 信号置信度 + 方向 —— 一致性
4. 精选分 = 信号分映射 + 共振加成 + 置信加成，排序截取 top_n

精选理由生成：展示该股票入选的核心理由（信号方向/趋势/关键因子）。
"""
import datetime as dt

from app.core.logging import get_logger
from app.services.signal_service import get_signal
from app.services.stock_service import resolve_ts_code

logger = get_logger("refine", "calc")

DEFAULT_TOP_N = 10


def refine_stocks(
    candidates: list[dict],
    top_n: int = DEFAULT_TOP_N,
    min_signal_score: float = -10,
    source: str = "",
) -> list[dict]:
    """对初选候选做深度精选。

    candidates: [{symbol, name, score, reasons/hits, ...}]（初选结果）
    返回按精选分排序的 top_n，附精选理由。

    `source`（2026-09-20 ⑪ 埋点）：**仅供影子埋点标注调用入口**（`screener_<id>` / `industry_*` /
    `morning`），**不参与任何选股/排序逻辑、不影响返回值**。
    """
    if not candidates:
        return []

    refined = []
    for c in candidates[:60]:  # 最多处理 60 只，防性能问题
        symbol = c.get("symbol") or (c.get("ts_code") or "").split(".")[0]
        try:
            ts_code = resolve_ts_code(symbol)
            if ts_code is None:
                continue
            card = get_signal(ts_code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("精选 %s 失败: %s", symbol, exc)
            continue
        if card is None:
            continue

        signal = card["signal"]
        s_score = signal["score"]  # -100~100
        if s_score < min_signal_score:
            continue  # 信号偏空，直接淘汰

        # 共振星级
        resonance = card.get("trend", {}).get("resonance", {})
        level = resonance.get("level", 3) if isinstance(resonance, dict) else 3
        trend_label = resonance.get("label", "") if isinstance(resonance, dict) else ""

        # 精选分：信号分(0~100 映射) × 0.7 + 共振星级 × 6 + 置信加成
        mapped = (s_score + 100) / 2  # -100~100 -> 0~100
        confidence_bonus = {"强": 8, "中": 4, "弱": 1}.get(signal.get("confidence", ""), 0)
        refine_score = mapped * 0.7 + level * 6 + confidence_bonus

        # 精选理由
        reasons = _build_reasons(c, signal, resonance, trend_label)
        # "为什么选它 + 为什么能涨" 逻辑链
        why_pick = _build_why(c, signal, resonance, trend_label)

        refined.append(
            {
                "symbol": symbol,
                "ts_code": card.get("ts_code", ""),
                "name": c.get("name") or card.get("name", ""),
                "refine_score": round(refine_score, 1),
                "signal_score": s_score,
                "direction": signal.get("direction", "hold"),
                "confidence": signal.get("confidence", ""),
                "trend_label": trend_label,
                "trend_level": level,
                "reasons": reasons,
                "why_pick": why_pick,
                "entry": card.get("levels", {}).get("entry", []),
                "stop": card.get("levels", {}).get("stop"),
            }
        )

    # 方向优先（买入 > 观望），再按精选分
    dir_rank = {"buy": 0, "hold": 1, "sell": 2}
    refined.sort(key=lambda x: (dir_rank.get(x["direction"], 1), -x["refine_score"]))
    top = refined[:top_n]
    # 【2026-09-19 DSH · 件⑲ 影子实验（老大已准「可以」）】**只记录、不改输出**：
    #   同一候选池再按**事前写死**的反向分排一遍（设计件 §二），落影子台账；
    #   任何异常一律吞掉（两层 try/except），**返回对象与改动前完全相同**（同一个 list）。
    try:
        from app.services.refine_shadow_service import record as _shadow_record
        # ⑪ 埋点（2026-09-20）：额外把**完整候选池** `refined` 交给埋点落库（台账那一份仍是 `top`）
        _shadow_record(top, source=source, pool=refined)
    except Exception:
        pass
    return top


def _build_reasons(c: dict, signal: dict, resonance, trend_label: str) -> list[str]:
    """构建精选理由：方向 + 趋势 + 初选因子 + 价位。"""
    reasons = []

    # 初选命中（选股器条件/竞价因子）
    hits = c.get("hits") or c.get("reasons") or []
    if hits:
        reasons.append("初选命中：" + "、".join(str(h) for h in hits[:3]))

    # 信号方向
    dir_label = {"buy": "买入信号", "sell": "卖出信号", "hold": "观望"}.get(signal.get("direction"), "")
    if dir_label:
        reasons.append(f"六维信号：{dir_label}（{signal.get('score', 0):+.1f}分）")

    # 趋势共振
    if trend_label:
        reasons.append(f"趋势：{trend_label}")

    # 置信度
    if signal.get("confidence") in ("强", "中"):
        reasons.append(f"信号置信度：{signal['confidence']}")

    # 参考价位
    levels = c.get("levels")
    if levels and levels.get("entry"):
        entry = levels["entry"]
        reasons.append(f"参考买入 {entry[0]}~{entry[1]}")
    elif isinstance(resonance, dict) and resonance.get("entry"):
        reasons.append(f"参考买入 {resonance['entry'][0]}~{resonance['entry'][1]}")

    return reasons[:5]


def _build_why(c: dict, signal: dict, resonance, trend_label: str) -> list[str]:
    """生成"为什么选它 + 为什么能涨"的逻辑链叙述。

    结构：① 触发条件 → ② 方向/趋势确认 → ③ 上涨驱动力 → ④ 参考价位。
    用连续叙述而非碎片理由，让用户看懂一条完整的投资逻辑。
    """
    why = []

    # ① 触发条件（初选命中的核心信号）
    hits = c.get("hits") or c.get("reasons") or []
    if hits:
        why.append(f"入选触发：{'、'.join(str(h) for h in hits[:2])}")

    # ② 方向与趋势
    direction = signal.get("direction", "hold")
    score = signal.get("score", 0)
    if direction == "buy":
        why.append(f"六维信号偏多（{score:+.1f}分），多维度共振向上")
    elif direction == "hold":
        if trend_label and ("主升" in trend_label or "多头" in trend_label):
            why.append(f"趋势 {trend_label}，方向向上确认")
        else:
            why.append(f"趋势 {trend_label or '震荡'}，处于蓄势阶段")
    else:
        why.append("信号偏空，谨慎观察")

    # ③ 上涨驱动力（共振 + 置信）
    level = resonance.get("level", 3) if isinstance(resonance, dict) else 3
    if level >= 4:
        why.append(f"多周期共振 {level} 星，上涨动能强")
    if signal.get("confidence") in ("强", "中"):
        why.append(f"信号置信度{signal['confidence']}，可靠性较高")

    # ④ 参考价位
    levels = c.get("levels")
    entry = None
    if levels and levels.get("entry"):
        entry = levels["entry"]
    elif isinstance(resonance, dict) and resonance.get("entry"):
        entry = resonance["entry"]
    if entry and len(entry) >= 2:
        why.append(f"参考买入 {entry[0]}~{entry[1]}，跌破需重新评估逻辑")

    return why[:4]
