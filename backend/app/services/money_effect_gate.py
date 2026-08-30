"""赚钱效应市场级闸门：把"昨日涨停今日表现"转成选股前的明确操作指令。

顶尖投资者共识：个股策略再强，也要看"大盘是否在发钱"。
赚钱效应（昨日涨停今日平均涨幅）是最直接的市场级赚钱效应度量：
- 昨日涨停今天普遍溢价 → 市场在发钱，可以积极做多
- 昨日涨停今天闷杀 → 市场在抢钱，任何选股策略都应降级

闸门三档：
- 绿灯（绿）：昨日涨停今日均涨 ≥ 1%，赚钱效应好，正常选股
- 黄灯（黄）：0% ~ 1%，赚钱效应平淡，谨慎选股、降仓位
- 红灯（红）：< 0%，亏钱效应，空仓或极轻仓

输出：gate（green/yellow/red）+ 操作指令 + 是否放行选股。
"""
from app.core.logging import get_logger

logger = get_logger("money_effect_gate", "calc")

GREEN_THRESHOLD = 1.0  # ≥1% 赚钱效应好
RED_THRESHOLD = 0.0  # <0% 亏钱效应


def money_effect_gate(prev_limit_up_avg_pct: float | None) -> dict:
    """赚钱效应闸门判定。

    输入：prev_limit_up_avg_pct = 昨日涨停股今日平均涨幅%
    输出：{gate, label, allow, advice}
    """
    if prev_limit_up_avg_pct is None:
        return {
            "gate": "yellow",
            "label": "无昨日涨停数据",
            "allow": True,
            "advice": "无赚钱效应数据（可能冰点或数据缺失），保守操作",
        }

    if prev_limit_up_avg_pct >= GREEN_THRESHOLD:
        return {
            "gate": "green",
            "label": "赚钱效应好",
            "allow": True,
            "advice": f"昨日涨停今日均涨 {prev_limit_up_avg_pct:+.1f}%，市场在发钱，可正常选股",
        }
    if prev_limit_up_avg_pct >= RED_THRESHOLD:
        return {
            "gate": "yellow",
            "label": "赚钱效应平淡",
            "allow": True,
            "advice": f"昨日涨停今日均涨 {prev_limit_up_avg_pct:+.1f}%，赚钱效应弱，谨慎选股、降仓位",
        }
    return {
        "gate": "red",
        "label": "亏钱效应",
        "allow": False,
        "advice": f"昨日涨停今日均跌 {prev_limit_up_avg_pct:+.1f}%，市场在抢钱，建议空仓或极轻仓",
    }


def get_market_gate() -> dict:
    """获取当前市场赚钱效应闸门（仅用当日数据判断）。

    原则（按需求）：赚钱效应必须基于"当天已产生的数据"——当日 K 线未更新到
    今天（早盘前/非交易日/当日未收盘落库）时，不拿上一交易日数据冒充判断，
    返回 gate="pending"（等待当日数据）。
    """
    import datetime as dt

    try:
        from app.core.database import SessionLocal
        from app.models.kline import KlineDaily
        from sqlalchemy import select

        today = dt.date.today().isoformat()
        db = SessionLocal()
        try:
            latest = db.execute(
                select(KlineDaily.trade_date).order_by(KlineDaily.trade_date.desc()).limit(1)
            ).scalar_one_or_none()
        finally:
            db.close()

        # 当日数据未产生：K 线最新日期 < 今天（早盘前 / 非交易日 / 当日未落库）
        if not latest or latest < today:
            return {
                "gate": "pending",
                "data_date": latest or "",
                "label": "当日数据未产生",
                "allow": True,
                "advice": "赚钱效应需当日数据（开盘后自动更新、收盘后落库）。当前最新为 "
                f"{latest or '无'} 的数据，不据此判断今日闸门——操作以保守为主，等当日数据就绪后自动更新。",
                "is_pending": True,
            }

        # 当日数据已产生：用当日数据正常判断
        from app.services.emotion_service import calc_emotion

        emotion = calc_emotion(trade_date=today)
        prev_avg = emotion.get("prev_limit_up_avg_pct") if "error" not in emotion else None
        gate = money_effect_gate(prev_avg)
        gate["emotion_phase"] = emotion.get("emotion_phase", "")
        gate["prev_limit_up_avg_pct"] = prev_avg
        gate["data_date"] = today
        gate["is_pending"] = False
        return gate
    except Exception as exc:  # noqa: BLE001
        logger.warning("赚钱效应闸门获取失败: %s", exc)
        return {"gate": "pending", "label": "闸门获取失败", "allow": True, "advice": "保守操作", "is_pending": True}
