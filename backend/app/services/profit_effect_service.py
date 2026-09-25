"""赚钱效应指标：个股层面的"近期持有能否赚钱"的综合度量。

定义（A股语境）：赚钱效应 = 近期买入该股的投资者平均盈利程度。
高赚钱效应 = 近期上涨 + 上涨持续 + 创新高（赚钱效应扩散，吸引增量资金）。

评分体系（满分 100）：
1. 20日累计涨幅（40 分）：中期赚钱幅度，最核心
2. 5日累计涨幅（25 分）：近期动量，赚钱效应是否仍在延续
3. 20日上涨天数占比（20 分）：上涨持续性（天天涨 vs 脉冲式涨）
4. 突破新高（15 分）：20/60日新高，赚钱效应扩散的标志

用途：
- 早盘宝/盘尾宝作为新增选股维度（赚钱效应强的股票更容易吸引资金）
- 也可独立查询个股赚钱效应
"""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.services.forward_return import cum_return_pct, day_ratio

logger = get_logger("profit_effect", "calc")


def calc_profit_effect(ts_code: str, lookback: int = 20) -> dict | None:
    """计算个股赚钱效应（基于最近 lookback 个交易日）。

    返回 {score, ret_5d, ret_20d, up_ratio, is_20d_high, is_60d_high, label}
    """
    db = SessionLocal()
    try:
        krows = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .limit(max(lookback, 60))
            )
            .scalars()
            .all()
        )
    finally:
        db.close()

    if len(krows) < 5:
        return None
    krows = list(reversed(krows))  # 升序

    closes = [k.close for k in krows if k.close is not None]
    if len(closes) < 5:
        return None
    # 与 `closes` 对齐：下面算累计涨幅要按「有效收盘」的尾部取窗口，故同步剔除空收盘行
    krows = [k for k in krows if k.close is not None]

    last = closes[-1]

    # 20日累计涨幅 / 5日累计涨幅：一律走「日收益累乘」（派单 20260925-1746 §二）。
    # 原 `last/closes[-21]-1` 是**跨除权日端点比值** ⇒ 前端会显示 -29% 级假暴跌。
    # 窗口对齐（易错，已踩）：改前取 `closes[max(0,len-21):]` = 21 个收盘价 = **20 段**收益；
    # 改后每条 K 线贡献 1 段 ⇒ 须取 **20 条**，即 `krows[max(1, len-20):]`。
    # 若不去掉首条，会多累乘一段（首条相对窗口外前一日）⇒ 无除权票也会凭空差 0.4~3 pct 点。
    # `pct_chg` 缺失致窗口作废时保持既有 0.0 缺省（本处只换算法，不改字段语义与类型）。
    _r20 = cum_return_pct([day_ratio(k) for k in krows[max(1, len(krows) - 20) :]])
    ret_20d = _r20 if _r20 is not None else 0.0
    _r5 = cum_return_pct([day_ratio(k) for k in krows[max(1, len(krows) - 5) :]])
    ret_5d = _r5 if _r5 is not None else 0.0

    # 20日上涨天数占比
    recent = closes[-min(20, len(closes)):]
    up_days = sum(1 for i in range(1, len(recent)) if recent[i] > recent[i - 1])
    up_ratio = (up_days / max(1, len(recent) - 1)) * 100

    # 创新高
    recent_20 = closes[-min(20, len(closes)):]
    recent_60 = closes[-min(60, len(closes)):]
    is_20d_high = last >= max(recent_20[:-1]) if len(recent_20) > 1 else False
    is_60d_high = last >= max(recent_60[:-1]) if len(recent_60) > 1 else False

    # 评分
    score = 0.0
    reasons = []

    # 1. 20日涨幅（40分）
    if ret_20d >= 20:
        score += 40
        reasons.append(f"20日涨幅{ret_20d:+.1f}%，赚钱效应强")
    elif ret_20d >= 10:
        score += 30
        reasons.append(f"20日涨幅{ret_20d:+.1f}%")
    elif ret_20d >= 3:
        score += 20
        reasons.append(f"20日涨幅{ret_20d:+.1f}%")
    elif ret_20d >= -3:
        score += 10
        reasons.append(f"20日走平{ret_20d:+.1f}%")
    else:
        reasons.append(f"20日下跌{ret_20d:+.1f}%，赚钱效应差")

    # 2. 5日涨幅（25分）
    if ret_5d >= 8:
        score += 25
        reasons.append(f"5日涨幅{ret_5d:+.1f}%，动量强劲")
    elif ret_5d >= 3:
        score += 18
        reasons.append(f"5日涨幅{ret_5d:+.1f}%")
    elif ret_5d >= 0:
        score += 10
        reasons.append(f"5日走平{ret_5d:+.1f}%")
    else:
        reasons.append(f"5日回调{ret_5d:+.1f}%")

    # 3. 上涨持续性（20分）
    if up_ratio >= 70:
        score += 20
        reasons.append(f"20日上涨天数占比{up_ratio:.0f}%，持续性强")
    elif up_ratio >= 55:
        score += 13
        reasons.append(f"上涨天数占比{up_ratio:.0f}%")
    elif up_ratio >= 40:
        score += 7
        reasons.append(f"上涨天数占比{up_ratio:.0f}%")
    else:
        reasons.append(f"上涨天数占比{up_ratio:.0f}%，持续性差")

    # 4. 创新高（15分）
    if is_20d_high:
        score += 15
        reasons.append("突破20日新高，赚钱效应扩散")
    elif is_60d_high:
        score += 8
        reasons.append("接近60日高位")

    # 标签
    if score >= 75:
        label = "赚钱效应强"
    elif score >= 55:
        label = "赚钱效应中等"
    elif score >= 35:
        label = "赚钱效应弱"
    else:
        label = "亏钱效应"

    return {
        "score": round(min(score, 100), 1),
        "ret_5d": round(ret_5d, 2),
        "ret_20d": round(ret_20d, 2),
        "up_ratio": round(up_ratio, 1),
        "is_20d_high": is_20d_high,
        "is_60d_high": is_60d_high,
        "label": label,
        "reasons": reasons,
    }
