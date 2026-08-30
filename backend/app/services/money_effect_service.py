"""赚钱效应 3-5 日趋势：判断市场赚钱效应升温/降温。

单日 prev_limit_up_avg_pct（昨日涨停股今日均涨%）波动大，游资更看重
3-5 日趋势：最近3日均值 vs 再前3日均值 → 升温/降温/持平。
"""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.emotion import EmotionDaily


def _mean(vals: list[float]) -> float | None:
    """序列均值（保留2位），空序列返回 None。"""
    if not vals:
        return None
    return round(sum(vals) / len(vals), 2)


def money_effect_trend(rows: list[dict]) -> dict:
    """纯函数：由 EmotionDaily 序列（trade_date 升序）计算赚钱效应趋势。

    rows 每条需含 prev_limit_up_avg_pct（可为 None），可选 trade_date。
    返回 5 个键：
    - trend_3d/trend_5d：最近3日/5日 prev_limit_up_avg_pct 均值（窗口不足取可用值）
    - improving：最近3日均值 > 再前3日均值 → True；数据不足 → None
    - label：赚钱效应升温/降温/持平/数据不足
    - recent：最近5条原始记录
    """
    # recent：最近5条原始记录（保留 None 原值，不剔除）
    recent = [
        {
            "trade_date": r.get("trade_date"),
            "prev_limit_up_avg_pct": r.get("prev_limit_up_avg_pct"),
        }
        for r in rows[-5:]
    ]

    # 有效赚钱效应序列（剔除 None）
    vals = [
        r.get("prev_limit_up_avg_pct")
        for r in rows
        if r.get("prev_limit_up_avg_pct") is not None
    ]
    n = len(vals)

    # 有效数据 <2 日 → 无法判断趋势
    if n < 2:
        return {
            "trend_3d": None,
            "trend_5d": None,
            "improving": None,
            "label": "数据不足",
            "recent": recent,
        }

    # 最近3日/5日均值（vals[-k:] 窗口不足时自动取全部可用值）
    trend_3d = _mean(vals[-3:])
    trend_5d = _mean(vals[-5:])

    # improving：需至少6个有效值才能比较"最近3日 vs 再前3日"
    improving = None
    if n >= 6:
        prev_3 = _mean(vals[-6:-3])
        improving = trend_3d > prev_3

    # label 判定：升温需 improving 且均值为正；降温需降温且均值为负；否则持平
    if improving is True and trend_3d > 0:
        label = "赚钱效应升温"
    elif improving is False and trend_3d < 0:
        label = "赚钱效应降温"
    else:
        label = "赚钱效应持平"

    return {
        "trend_3d": trend_3d,
        "trend_5d": trend_5d,
        "improving": improving,
        "label": label,
        "recent": recent,
    }


def get_money_effect_trend(days: int = 10) -> dict:
    """查询 EmotionDaily 近 days 天（trade_date 升序）组装 rows 后计算趋势。

    查不到数据时由 money_effect_trend 返回全 None + "数据不足"。
    """
    db = SessionLocal()
    try:
        objs = (
            db.execute(
                select(EmotionDaily)
                .order_by(EmotionDaily.trade_date.desc())
                .limit(days)
            )
            .scalars()
            .all()
        )
        # 反转为 trade_date 升序，组装成纯函数入参 rows
        rows = [
            {
                "trade_date": o.trade_date,
                "prev_limit_up_avg_pct": o.prev_limit_up_avg_pct,
            }
            for o in reversed(objs)
        ]
        return money_effect_trend(rows)
    finally:
        db.close()
