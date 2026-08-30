"""信号融合引擎：五维加权 -> 综合分 -> 方向/置信度/市场乘数。

公式（技术方案 5.3）：
    综合分 S = Σ(维度score × 权重)
    方向：S > +20 买入；S < -20 卖出；否则观望
    置信度：≥4维同号 -> 强；≥3维 -> 中；否则 弱
    市场乘数：温度≥70 -> ×1.2；≤30 -> ×0.8
"""
from __future__ import annotations

# 维度权重（可调）
DIM_WEIGHTS = {
    "technical": 0.25,  # 技术面
    "fund": 0.20,       # 资金面
    "news": 0.15,       # 资讯面
    "futures": 0.10,    # 衍生品面
    "market": 0.10,     # 外围市场面
    "fundamental": 0.20,  # 基本面（财务+估值）
}

BUY_THRESHOLD = 20
SELL_THRESHOLD = -20


def fuse(dims: dict[str, dict], market_temp: float | None = None) -> dict:
    """融合五维信号。

    dims: {dim_name: {"score": int, "signals": [...]}}
    market_temp: 市场温度 0-100（用于乘数）
    """
    # 归一化权重：只统计有信号的维度（无信号维度记中性 0 但不稀释）
    active = [d for d, v in dims.items() if v.get("score", 0) != 0 or v.get("signals")]
    total_w = sum(DIM_WEIGHTS.get(d, 0) for d in active) or 1.0

    raw = 0.0
    dim_details = []
    for name, v in dims.items():
        w = DIM_WEIGHTS.get(name, 0)
        score = v.get("score", 0)
        if name in active:
            raw += score * w / total_w
        dim_details.append(
            {
                "dim": name,
                "label": _DIM_LABELS.get(name, name),
                "weight": w,
                "score": score,
                "signals": v.get("signals", []),
            }
        )

    # 市场乘数
    multiplier = 1.0
    if market_temp is not None:
        if market_temp >= 70:
            multiplier = 1.2
        elif market_temp <= 30:
            multiplier = 0.8
    final = raw * multiplier
    final = max(-100.0, min(100.0, final))

    # 方向
    if final > BUY_THRESHOLD:
        direction = "buy"
    elif final < SELL_THRESHOLD:
        direction = "sell"
    else:
        direction = "hold"

    # 置信度：同号维度数
    same = 0
    for d in dim_details:
        s = d["score"]
        if (s > 5 and final > 0) or (s < -5 and final < 0):
            same += 1
    if same >= 4:
        confidence = "强"
    elif same >= 3:
        confidence = "中"
    elif direction != "hold":
        confidence = "弱"
    else:
        confidence = "观望"

    return {
        "direction": direction,
        "score": round(final, 1),
        "raw_score": round(raw, 1),
        "confidence": confidence,
        "multiplier": multiplier,
        "dims": dim_details,
        "threshold": {"buy": BUY_THRESHOLD, "sell": SELL_THRESHOLD},
    }


_DIM_LABELS = {
    "technical": "技术面",
    "fund": "资金面",
    "news": "资讯情绪",
    "futures": "衍生品",
    "market": "外围市场",
    "fundamental": "基本面",
}
