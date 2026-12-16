"""大盘总览 API 路由。"""
from fastapi import APIRouter

from app.core.logging import get_logger
from app.services.market_service import get_external, get_overview
from app.services.news_service import get_market_news

logger = get_logger("market_api", "sys")

router = APIRouter(prefix="/market", tags=["market"])
@router.get("/overview")
def overview():
    """大盘总览：主要指数 + 涨跌分布 + 市场温度计。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_overview()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"数据源失败: {exc}", "data": None}


@router.get("/external")
def external():
    """外围联动：国际市场 + 股指期货。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_external()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"数据源失败: {exc}", "data": None}


@router.get("/news")
def news(limit: int = 8):
    """昨日今晨利好/利空消息聚合。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_market_news(limit=limit)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"新闻聚合失败: {exc}", "data": None}


@router.get("/daily-brief")
def daily_brief():
    """每日决策摘要：环境 + 情绪 + 仓位建议 + 关注方向 + 风险。"""
    from app.services.daily_brief_service import get_daily_brief
    return {"code": 0, "msg": "ok", "data": get_daily_brief()}


@router.get("/environment")
def environment():
    """市场环境状态机：牛/熊/震荡 + 仓位乘数。"""
    from app.services.market_environment_service import get_market_environment
    return {"code": 0, "msg": "ok", "data": get_market_environment()}


@router.get("/money-effect")
def money_effect(days: int = 10):
    """赚钱效应 3-5 日趋势。"""
    from app.services.money_effect_service import get_money_effect_trend
    return {"code": 0, "msg": "ok", "data": get_money_effect_trend(days=days)}


@router.get("/realtime-quotes")
def realtime_quotes(symbols: str = ""):
    """轻量实时行情（2s 滚动）：默认主页指数+自选；symbols=逗号分隔 6 位代码（个股页）。"""
    try:
        from app.services.market_service import get_realtime_quotes

        return {"code": 0, "msg": "ok", "data": get_realtime_quotes(symbols=symbols)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("实时行情失败: %s", exc)
        return {"code": 502, "msg": f"实时行情获取失败: {exc}", "data": []}


@router.get("/crowding")
def crowding(as_of: str | None = None):
    """拥挤度开关只读视图（B4）：板块换手率 > 全市场均值 2 倍 且 创 60 个交易日新高 ⇒ 拥挤。"""
    from app.services.crowding_service import get_crowding

    try:
        return {"code": 0, "msg": "ok", "data": get_crowding(as_of=as_of)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"拥挤度计算失败: {exc}", "data": None}
