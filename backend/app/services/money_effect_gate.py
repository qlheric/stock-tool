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


def _money_effect_gate_raw(prev_limit_up_avg_pct: float | None) -> dict:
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



def money_effect_gate(prev_limit_up_avg_pct: float | None) -> dict:
    """赚钱效应闸门（2026-12-16 B1 S1：allow 走统一仓位入口 money_gate 因子；文案先照旧）。

    allow 口径：gate=="red" ⇒ 0.0 ⇒ allow False；green/yellow ⇒ 1.0 ⇒ allow True（与旧返回逐值一致）。
    """
    from app.quant.position_scale import position_scale as _unified_scale

    r = _money_effect_gate_raw(prev_limit_up_avg_pct)
    r["allow"] = _unified_scale(money_gate=r.get("gate")) > 0.0
    return r


def get_market_gate() -> dict:
    """获取当前市场赚钱效应闸门。

    分层判定（2026-08-31 修复"早盘永远显示当日数据未产生"）：
    1. 当日实时数据（涨停池盘中即更新，calc_emotion(today) 可算出"昨日涨停今日表现"）→ 实时闸门；
    2. 当日数据尚未产生（早盘 9:26 前后/非交易日）→ 取 emotion_daily 最近一次完整快照
       作为"上一交易日参考"闸门（**明确标注 data_date 与 is_reference=True，不冒充当日判断**）——
       开盘前最好的参考就是最近一次收盘的赚钱效应，比"当日数据未产生"空牌有用得多；
    3. 两者皆无 → pending 保守。
    """
    import datetime as dt

    from sqlalchemy import select

    today = dt.date.today().isoformat()
    try:
        from app.core.database import SessionLocal
        from app.services.emotion_service import calc_emotion

        # 1. 当日实时数据
        try:
            emo_today = calc_emotion(trade_date=today)
            if "error" not in emo_today:
                prev_avg = emo_today.get("prev_limit_up_avg_pct")
                if prev_avg is not None:
                    gate = money_effect_gate(prev_avg)
                    gate["emotion_phase"] = emo_today.get("emotion_phase", "")
                    gate["prev_limit_up_avg_pct"] = prev_avg
                    gate["data_date"] = today
                    gate["is_pending"] = False
                    gate["is_reference"] = False
                    return gate
        except Exception as exc:  # noqa: BLE001
            logger.warning("当日赚钱效应计算失败（降级参考闸门）: %s", exc)

        # 2. 上一交易日完整快照 → 参考闸门（明确标注）
        from app.models.emotion import EmotionDaily

        db = SessionLocal()
        try:
            row = (
                db.execute(
                    select(EmotionDaily)
                    .where(EmotionDaily.prev_limit_up_avg_pct.isnot(None))
                    .order_by(EmotionDaily.trade_date.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
        finally:
            db.close()

        if row is not None:
            gate = money_effect_gate(row.prev_limit_up_avg_pct)
            gate["emotion_phase"] = row.emotion_phase or ""
            gate["prev_limit_up_avg_pct"] = row.prev_limit_up_avg_pct
            gate["data_date"] = row.trade_date
            gate["is_pending"] = False
            gate["is_reference"] = True
            # 豆包方案A（2026-08-31）：label 保留状态+参考标记，advice 保持干净，
            # reference_note 独立展示并告知切换时间；日期缩短 2026-08-28 → 8/28
            _short = (row.trade_date or "")[5:].replace("-", "/").lstrip("0") or row.trade_date
            gate["label"] = f"{gate['label']} · 参考（{_short}）"
            gate["reference_note"] = f"基于 {_short} 收盘数据 · 9:30 开盘后自动切换为实时"
            return gate

        # 3. 无任何数据 → pending 保守
        return {
            "gate": "pending",
            "data_date": "",
            "label": "暂无赚钱效应数据",
            "allow": True,
            "advice": "情绪快照尚未积累（新项目初期），保守操作，等数据就绪后自动更新。",
            "is_pending": True,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("赚钱效应闸门获取失败: %s", exc)
        return {"gate": "pending", "label": "闸门获取失败", "allow": True, "advice": "保守操作", "is_pending": True}
