"""个股速查卡 API 路由（P3 个股一页通）。"""
from fastapi import APIRouter

from app.services.stock_card_service import get_stock_card

router = APIRouter(prefix="/stock-card", tags=["stock-card"])


@router.get("/{symbol}")
def stock_card(symbol: str):
    """个股速查卡：基本信息/板块/行情/财务/估值/解禁/质押/龙虎榜/题材。

    symbol 支持 6 位代码，也兼容 sh600519 / 600519.SH 等前缀写法（服务内归一化）。
    data 含 error 键时（如未找到股票）仍返回 200，data 原样透传。
    """
    return {"code": 0, "msg": "ok", "data": get_stock_card(symbol)}
