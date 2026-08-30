"""备份 API 路由（手动触发 + 查看列表）。"""
from fastapi import APIRouter

from app.services.backup_service import backup_now, list_backups

router = APIRouter(prefix="/backup", tags=["backup"])


@router.get("/list")
def backups():
    """列出所有备份。"""
    try:
        return {"code": 0, "msg": "ok", "data": list_backups()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"备份列表获取失败: {exc}", "data": None}


@router.post("/now")
def backup():
    """立即执行一次数据库备份。"""
    try:
        result = backup_now()
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"备份失败: {exc}", "data": None}
