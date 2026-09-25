"""风控心跳总览路由（DSH `20260923-1610` §二）—— **只读**。

契约：豆包 `2026-09-23-r1-risk-heartbeat-design-doubao.md` §4.2。
挂载：`main.py:_mount_routers` 自动发现 ⇒ `prefix=/api/v1` + 本模块 `/heartbeat`。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import heartbeat_service

router = APIRouter(prefix="/heartbeat", tags=["heartbeat"])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """各关键 job 最近成功时刻 + 秒级预警最近 15 轮 `checked/triggered/failed/degraded`。

    只读、无副作用；拿不到留痕的项返回 `unknown` / `null`，**不用 0 冒充**。
    """
    return {"code": 0, "msg": "ok", "data": heartbeat_service.get_overview(db)}
