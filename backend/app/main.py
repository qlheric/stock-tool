"""FastAPI 应用入口。

启动：uvicorn app.main:app --reload --port 8765
手机/局域网部署：uvicorn app.main:app --host 0.0.0.0 --port 8765
（前端需先构建：frontend 目录执行 npm run build，dist 由本服务直接托管）
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  导入以注册全部 ORM 模型
from app.api.routers import alert, backtest, concept, etf, evolution, fund_overview, health, index, journal, knowledge, market, market_struct, microdragon, morning, qr, real_position, rebound, reports, risk, screener, signal, sim, stock, stock_card, tail, tomorrow_watch, trap, watchlist, backup, emotion, portfolio
from app.collectors.scheduler import start_scheduler, stop_scheduler
from app.core.config import settings
from app.core.database import Base, engine
from app.core.logging import get_logger
from app.tools.obsidian_reader import search_notes, get_note_by_path, get_project_knowledge

logger = get_logger("main", "sys")

# 前端构建产物目录（frontend/dist），存在时由后端托管，支持手机/局域网单端口访问
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 启动时自动建表（后续步骤 ORM 模型加入后生效）
    Base.metadata.create_all(bind=engine)
    logger.info("应用启动完成，数据库: %s", engine.url)
    start_scheduler()
    # 启动即写调度器活性标记（D7）：watchdog 活性检查用，防止首个心跳到来前被误判停摆
    try:
        import os

        from app.core.config import LOG_DIR

        (LOG_DIR / "scheduler_alive.txt").write_text(
            f"{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} (startup)\n",
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("启动活性标记写入失败: %s", exc)
    # 后台预热热点缓存（大盘概览/资金概览），避免首次访问等待
    import threading

    def _prewarm() -> None:
        try:
            from app.services.fund_overview_service import get_fund_overview
            from app.services.market_service import get_overview

            get_overview(use_cache=False)  # 首次拉取并写缓存
            get_fund_overview(use_cache=False)
            logger.info("热点缓存预热完成")
        except Exception as exc:  # noqa: BLE001
            logger.warning("缓存预热失败: %s", exc)

    def _selfheal() -> None:
        """启动自愈：检查当天数据完整性，断网续联后补齐可补数据。

        - 交易日且已收盘（15:00 后）：当天 K 线缺失 → 后台补拉（幂等增量）
        - 早盘宝/尾盘宝锁定文件缺失：实时快照不可补，仅记日志（宁缺毋滥）
        - 复盘/明日关注等由收盘数据生成的：下次访问自动生成
        """
        import datetime as dt

        from app.utils.trade_calendar import is_trade_day

        try:
            today = dt.date.today().isoformat()
            now = dt.datetime.now()
            if not is_trade_day(today) or now.time() < dt.time(15, 30):
                return  # 非交易日或未收盘，无需补
            # 当天 K 线完整性检查（基准 = 最近历史交易日条数，约全市场数量）
            from app.services.fetch_service import fetch_daily_kline_safe, kline_completeness

            st = kline_completeness(today)
            if not st["need"]:
                return  # K 线已基本齐全
            logger.info("启动自愈：今日 K 线仅 %s 条（基准 %s），后台补拉…", st["count"], st["base"])
            fetch_daily_kline_safe(incremental_days=5)
            # 补拉后回填胜率
            try:
                from app.collectors.jobs import _run_winrate_backfill

                _run_winrate_backfill()
            except Exception:  # noqa: BLE001
                pass
            logger.info("启动自愈：今日数据补齐完成")
        except Exception as exc:  # noqa: BLE001
            logger.warning("启动自愈失败: %s", exc)

    threading.Thread(target=_prewarm, daemon=True).start()
    if settings.scheduler_enabled:
        threading.Thread(target=_selfheal, daemon=True).start()
    yield
    stop_scheduler()
    logger.info("应用关闭")


app = FastAPI(
    title=settings.app_name,
    version="0.2.0-beta2",
    description="股票智能监控 · 选股 · 波段交易辅助工具（beta2：因子体系+周期进化+参数进化+消息有效性）",
    lifespan=lifespan,
    docs_url=None,     # 生产关闭 Swagger 文档
    redoc_url=None,
    openapi_url=None,  # 关闭 /openapi.json（防 API 结构暴露）
)

# 开发期跨域（前端 Vite 在 5173）
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 鉴权中间件：access_token 非空时启用，所有 /api/ 请求需带 token
# 豁免：/api/v1/health（健康检查）、静态资源、二维码图片（精确匹配，防止 /healthXXX 前缀绕过）
_OPEN_PATHS = ("/api/v1/health",)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    token = settings.access_token
    path = request.url.path

    # 仅校验 API 路径，且 token 已配置
    if token and path.startswith("/api/") and path not in _OPEN_PATHS:
        provided = request.query_params.get("token") or request.headers.get("authorization", "").replace("Bearer ", "")
        import hmac

        if not provided or not hmac.compare_digest(provided, token):
            return JSONResponse(
                status_code=401,
                content={"code": 401, "msg": "未授权访问，请提供正确的访问口令", "data": None},
            )

    return await call_next(request)

app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(market.router, prefix=settings.api_prefix)
app.include_router(stock.router, prefix=settings.api_prefix)
app.include_router(screener.router, prefix=settings.api_prefix)
app.include_router(signal.router, prefix=settings.api_prefix)
app.include_router(alert.router, prefix=settings.api_prefix)
app.include_router(backtest.router, prefix=settings.api_prefix)
app.include_router(reports.router, prefix=settings.api_prefix)
app.include_router(watchlist.router, prefix=settings.api_prefix)
app.include_router(sim.router, prefix=settings.api_prefix)
app.include_router(morning.router, prefix=settings.api_prefix)
app.include_router(etf.router, prefix=settings.api_prefix)
app.include_router(index.router, prefix=settings.api_prefix)
app.include_router(fund_overview.router, prefix=settings.api_prefix)
app.include_router(qr.router, prefix=settings.api_prefix)
app.include_router(tail.router, prefix=settings.api_prefix)
app.include_router(microdragon.router, prefix=settings.api_prefix)
app.include_router(rebound.router, prefix=settings.api_prefix)
app.include_router(tomorrow_watch.router, prefix=settings.api_prefix)
app.include_router(backup.router, prefix=settings.api_prefix)
app.include_router(emotion.router, prefix=settings.api_prefix)
app.include_router(portfolio.router, prefix=settings.api_prefix)
app.include_router(risk.router, prefix=settings.api_prefix)
app.include_router(market_struct.router, prefix=settings.api_prefix)
app.include_router(concept.router, prefix=settings.api_prefix)
app.include_router(trap.router, prefix=settings.api_prefix)
app.include_router(knowledge.router, prefix=settings.api_prefix)
app.include_router(journal.router, prefix=settings.api_prefix)
app.include_router(stock_card.router, prefix=settings.api_prefix)
app.include_router(real_position.router, prefix=settings.api_prefix)
app.include_router(evolution.router, prefix=settings.api_prefix)


# 前端静态资源托管（生产模式）：手机/局域网通过 http://<host>:8765 直接访问
if FRONTEND_DIST.exists():

    @app.get("/")
    def root_page():
        """根路径返回前端页面（生产部署），替代 API JSON。

        no-cache：index.html 每次重新验证，保证新构建（新 JS hash）立即生效，
        避免浏览器缓存旧页面导致"打不开/内容不更新"（静态资源自带 hash 可长缓存）。
        """
        from fastapi.responses import Response

        content = (FRONTEND_DIST / "index.html").read_bytes()
        return Response(
            content=content,
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    logger.info("前端静态资源已托管: %s", FRONTEND_DIST)
else:

    @app.get("/")
    def root():
        return {"app": settings.app_name, "docs": "/docs", "health": "/api/v1/health"}

    logger.warning("未找到前端构建产物 %s，仅提供 API（开发模式请用 Vite 5173）", FRONTEND_DIST)
	
	


# 注册为 DSH 可调用的函数（根据你的 DSH 框架调整）
TOOLS = {
    "obsidian_search": {
        "description": "在 Obsidian 记忆库中搜索关键词，用于检索项目决策、踩坑记录、架构设计等",
        "parameters": {"query": "string"},
        "function": lambda q: search_notes(q),
    },
    "obsidian_read": {
        "description": "读取 Obsidian 记忆库中指定路径的笔记全文",
        "parameters": {"path": "string"},
        "function": lambda p: get_note_by_path(p),
    },
    "obsidian_knowledge": {
        "description": "获取 stock-tool 项目的完整知识库（决策/排障/进化记录）",
        "parameters": {},
        "function": lambda: get_project_knowledge("stock-tool"),
    },
}