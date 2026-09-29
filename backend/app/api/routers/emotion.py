"""市场情绪周期 API 路由。"""
from fastapi import APIRouter

from app.services.emotion_service import calc_emotion, save_emotion_if_ready

router = APIRouter(prefix="/emotion", tags=["emotion"])


@router.get("/today")
def today():
    """今日市场情绪周期（涨停池/连板/晋级率/赚钱效应）。"""
    try:
        result = calc_emotion()
        # 2026-09-29 DSH（⑤＋⑦ 收敛）：**当日数据未就绪时不得落库**（宁缺毋滥）。
        #   历史：原实现无条件 save_emotion ⇒ 任何人打开情绪页都会用"取数当刻的实时快照"
        #   覆写当日/昨日那一行（乐咕五列不带 trade_date，是实时快照）：
        #     实测 09-28 真值 9.0·冰点（涨停35/跌停60）被覆写成 40.0·震荡，09-22 真值 67.0·回暖
        #     被覆写成 57.0·退潮 —— 两次均由 kline 真值复算证实。
        #   现判据**唯一真源** = emotion_service.save_emotion_if_ready（与 20:15 定时任务同一函数，
        #   不再各处内联一份，避免口径漂移）：最新 K 线交易日 < 今日 ⇒ 未就绪 ⇒ 只返回、不落库。
        saved = save_emotion_if_ready(result)
        if not saved:
            return {"code": 0, "msg": "ok（当日数据未就绪，未落库）", "data": result}
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"情绪计算失败: {exc}", "data": None}
