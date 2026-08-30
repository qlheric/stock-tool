"""健康检查：验证服务与数据库连通性。"""
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    return {
        "code": 0,
        "msg": "ok",
        "data": {
            "status": "ok",
            "app": "stock-tool-backend",
            "db": db_status,
            "time": datetime.now().isoformat(timespec="seconds"),
        },
    }
