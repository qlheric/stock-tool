"""ETF API 路由：场内/场外筛选 + 板块分类 + 搜索 + 优质罗列。"""
from fastapi import APIRouter

from app.services.etf_categories import get_categories
from app.services.etf_service import quality_etf_list, screen_etf, screen_fund, search_etf

router = APIRouter(prefix="/etf", tags=["etf"])


@router.get("/categories")
def categories():
    """ETF 重要板块列表。"""
    return {"code": 0, "msg": "ok", "data": get_categories()}


@router.get("/quality")
def quality(per_category: int = 3):
    """优质 ETF 罗列：按板块聚合非炒作标的（搜索协助板块）。"""
    try:
        return {"code": 0, "msg": "ok", "data": quality_etf_list(per_category=per_category)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"优质罗列失败: {exc}", "data": None}


@router.get("/search")
def search(q: str, limit: int = 20):
    """ETF 搜索（名称/代码），附胜率指标（动量/规模/流动性/溢价/费率）+ 炒作甄别。"""
    try:
        return {"code": 0, "msg": "ok", "data": search_etf(q, limit=limit)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"ETF搜索失败: {exc}", "data": None}


@router.get("/screen")
def screen(kind: str = "all", limit: int = 10, refresh: bool = False, category: str = ""):
    """ETF 筛选。kind: all/on/off；category: 板块key（空=全部）。"""
    try:
        result = {}
        cache = not refresh
        if kind in ("all", "on"):
            result["on_market"] = screen_etf(limit=limit, from_cache=cache, category=category)
        if kind in ("all", "off"):
            result["off_market"] = screen_fund(limit=limit, from_cache=cache, category=category)
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"ETF筛选失败: {exc}", "data": None}
