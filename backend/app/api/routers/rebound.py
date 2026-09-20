"""龙头超跌反弹战法 API 路由（历史主升认证超跌反弹）。"""
import datetime as dt

from fastapi import APIRouter

from app.core.cache import cache
from app.services.rebound_service import run_rebound

router = APIRouter(prefix="/rebound", tags=["rebound"])


@router.get("/screen")
def screen(limit: int = 10, bg: bool = False):
    """运行龙头超跌反弹战法：主升认证 → 主升结束 → 急跌加速 → 买点 → 风控。结果按日期缓存 + 当日锁定。

    bg=True（大盘页轻量预览）：只读当日锁定结果；未锁定则触发一次后台生成并立即返回
    status=generating（不在请求里跑全市场扫描）。默认 False 保持反抽页同步生成行为。
    """
    cache_key = f"rebound:screen:{dt.date.today().isoformat()}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {"code": 0, "msg": "ok", "data": cached, "cached": True}
    try:
        result = run_rebound(limit=limit, bg=bg)
        # 未就绪态只短缓存 10s：否则后台生成完成后前端仍会拿到旧「生成中」
        ttl = 10 if result.get("status") == "generating" else 600
        cache.set(cache_key, result, ttl_seconds=ttl)
        return {"code": 0, "msg": "ok", "data": result, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"龙头超跌反弹运行失败: {exc}", "data": None}
