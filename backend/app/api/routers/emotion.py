"""市场情绪周期 API 路由。"""
from fastapi import APIRouter

from app.services.emotion_service import calc_emotion, save_emotion

router = APIRouter(prefix="/emotion", tags=["emotion"])


@router.get("/today")
def today():
    """今日市场情绪周期（涨停池/连板/晋级率/赚钱效应）。"""
    try:
        result = calc_emotion()
        save_emotion(result)
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"情绪计算失败: {exc}", "data": None}
