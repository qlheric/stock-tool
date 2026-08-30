"""复盘报告 API 路由。

报告生成耗时较长（约 60-90 秒：多策略选股 + 抽样回测），
因此按日期做文件缓存：当天报告生成一次后落盘，后续请求秒回。
?refresh=1 可强制重新生成。
"""
import datetime as dt
import json
from pathlib import Path

from fastapi import APIRouter, Query

from app.core.config import DATA_DIR
from app.services.report_service import generate_report

router = APIRouter(prefix="/reports", tags=["reports"])

REPORT_DIR = DATA_DIR / "reports"


def _cache_path(date: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    return REPORT_DIR / f"daily_{date}.json"


@router.get("/daily")
def daily(date: str = Query("", description="YYYY-MM-DD，默认今天"), refresh: int = 0):
    """获取每日复盘报告（按日期缓存，?refresh=1 强制重生成）。

    复盘仅在收盘后（工作日 15:00 起）生成：盘中请求返回 is_ready=false，
    且不读取旧缓存（避免盘中生成的不完整复盘被缓存一天）。
    """
    date = date or dt.date.today().isoformat()
    cache = _cache_path(date)

    # 今天的复盘：收盘前直接返回未就绪（不读缓存、不生成）
    if date == dt.date.today().isoformat():
        from app.utils.trade_calendar import is_trade_day

        now = dt.datetime.now()
        if not (is_trade_day(date) and now.time() >= dt.time(15, 0)):
            reason = "非交易日" if not is_trade_day(date) else "尚未收盘"
            return {
                "code": 0,
                "msg": "ok",
                "data": {
                    "date": date,
                    "generated_at": now.isoformat(timespec="seconds"),
                    "is_ready": False,
                    "reason": reason,
                    "available_time": "15:00",
                    "market": None,
                    "signals": [],
                    "watch": [],
                    "strategy_stats": [],
                    "forecast": None,
                },
                "cached": False,
            }

    if not refresh and cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            return {"code": 0, "msg": "ok", "data": data, "cached": True}
        except Exception:  # noqa: BLE001  缓存损坏则重新生成
            pass

    # 历史日期（非今天）：有缓存且非 refresh → 上面已返回；走到这里 = 无缓存 或 refresh=1
    if date != dt.date.today().isoformat():
        # 允许 refresh 重新生成（历史日期已收盘，用该日真实数据补生成复盘）
        if refresh:
            try:
                report = generate_report(date=date)
                try:
                    cache.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
                return {"code": 0, "msg": "ok", "data": report, "cached": False}
            except Exception as exc:  # noqa: BLE001
                return {"code": 502, "msg": f"报告生成失败: {exc}", "data": None}
        return {
            "code": 0,
            "msg": "ok",
            "data": {
                "date": date,
                "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
                "is_ready": False,
                "reason": "该日期无复盘数据",
                "available_time": "",
                "market": None,
                "signals": [],
                "watch": [],
                "strategy_stats": [],
                "forecast": None,
            },
            "cached": False,
        }

    try:
        report = generate_report(date=date)
        # 落盘缓存（失败不影响返回）
        try:
            cache.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            from app.core.logging import get_logger

            get_logger("reports_router", "sys").warning("报告缓存写入失败: %s", exc)
        return {"code": 0, "msg": "ok", "data": report, "cached": False}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"报告生成失败: {exc}", "data": None}


@router.get("/forecast")
def forecast():
    """操作预判（轻量）：大盘指引 + 持仓操作 + 早盘宝/盘尾宝建仓候选二次分析。"""
    from app.services.forecast_service import build_forecast

    try:
        return {"code": 0, "msg": "ok", "data": build_forecast()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"操作预判失败: {exc}", "data": None}
