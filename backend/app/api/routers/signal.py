"""信号卡片 API 路由。"""
import logging

from fastapi import APIRouter, HTTPException

from app.services.market_service import get_overview
from app.services.signal_service import get_signal
from app.services.stock_service import resolve_ts_code

router = APIRouter(prefix="/signal", tags=["signal"])


@router.get("/{code}")
def signal(code: str):
    """个股信号卡片：五维融合评分 + 参考价位 + 失效条件。"""
    ts_code = resolve_ts_code(code)
    if ts_code is None:
        raise HTTPException(status_code=404, detail=f"未找到股票 {code}")
    try:
        # 取市场温度作为乘数（失败不影响信号本身）
        market_temp = None
        try:
            market_temp = get_overview()["temperature"]["score"]
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("signal").warning("市场温度取数失败：%s", exc)

        result = get_signal(ts_code, market_temp=market_temp)
        if result is None:
            raise HTTPException(status_code=404, detail=f"股票 {code} 无数据")
        return {"code": 0, "msg": "ok", "data": result}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"信号生成失败: {exc}", "data": None}
