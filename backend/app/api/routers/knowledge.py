"""P3 战法知识库 API 路由：游资心法知识（按流派筛选）。"""
from fastapi import APIRouter

from app.services import knowledge_service

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("")
def list_knowledge(category: str = ""):
    """战法列表：items 按流派过滤（默认全部），categories 为去重后的全部流派。"""
    items = knowledge_service.get_knowledge(category)
    categories = sorted({it["category"] for it in knowledge_service.get_knowledge()})
    return {"code": 0, "msg": "ok", "data": {"items": items, "categories": categories}}
