"""市场资金概览：当日资金流入流出展示（市场温度计配套）。

数据源：
- 全市场主力净流入：腾讯快照（stock_zh_a_spot_tx，zljlr 字段）
- 行业资金流 TOP：本库 industry_flow（东财，已采集）
- 北向：本库 north_summary（2024-08 后净流入为 0，仅作参考）
"""
import datetime as dt

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.fundflow import IndustryFlow

logger = get_logger("fund_overview", "data")


@retry(max_tries=3)
def _fetch_tx_spot() -> list[dict]:
    """全市场快照（腾讯主源，新浪兜底；主力净流入字段必需）。"""
    from app.collectors.spot_adapter import fetch_spot

    return fetch_spot(require_fund=True)


def _f(v) -> float | None:
    try:
        if v is None or str(v).strip() in ("", "-", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def get_fund_overview(use_cache: bool = True) -> dict:
    """资金概览：全市场主力净流入 + 流入/流出家数 + 行业 TOP（TTL 缓存）。

    缓存策略：全市场快照（5543 只）对数据源压力大，盘中 60s / 盘外 10min；
    资金流为分钟级变化，60s 刷新足够（2s 滚动由腾讯 qt 轻量接口承担）。
    """
    from app.core.cache import cache, is_trading_time

    if use_cache:
        cached = cache.get("market:fund-overview")
        if cached is not None:
            return cached

    spot = _fetch_tx_spot()
    logger.info("资金概览：采集 %d 只快照", len(spot))

    # 全市场主力净流入汇总（万 -> 亿）
    total_inflow = 0.0
    inflow_count = 0  # 主力流入家数
    outflow_count = 0
    top_inflow: list[dict] = []
    top_outflow: list[dict] = []

    for s in spot:
        v = s["main_net_inflow"]
        if v is None:
            continue
        total_inflow += v / 1e4  # 万 -> 亿
        if v > 0:
            inflow_count += 1
            top_inflow.append({"symbol": s["symbol"], "name": s["name"], "net": v / 1e4, "pct_chg": s["pct_chg"]})
        else:
            outflow_count += 1
            top_outflow.append({"symbol": s["symbol"], "name": s["name"], "net": v / 1e4, "pct_chg": s["pct_chg"]})

    top_inflow.sort(key=lambda x: x["net"], reverse=True)
    top_outflow.sort(key=lambda x: x["net"])

    # 行业资金流 TOP（本库）：流入取最大正，流出取最小（负或最少流入）
    db = SessionLocal()
    try:
        today = dt.date.today().isoformat()
        ind_rows = (
            db.query(IndustryFlow)
            .filter(IndustryFlow.trade_date == today)
            .order_by(IndustryFlow.main_net_inflow.desc())
            .all()
        )
        industry_top_in = [
            {"industry": r.industry, "net": (r.main_net_inflow or 0), "pct": r.pct_chg}
            for r in ind_rows[:5]
            if r.main_net_inflow and r.main_net_inflow > 0
        ]
        neg = [r for r in ind_rows if r.main_net_inflow and r.main_net_inflow < 0]
        if neg:
            # 有流出：取流出最大的 5 个
            industry_top_out = [
                {"industry": r.industry, "net": (r.main_net_inflow or 0), "pct": r.pct_chg}
                for r in neg[-5:]
            ]
        else:
            # 普涨行情无流出：取流入最少的 5 个，net 仍为正（前端标注"流入最少"）
            industry_top_out = [
                {"industry": r.industry, "net": (r.main_net_inflow or 0), "pct": r.pct_chg}
                for r in ind_rows[-5:]
            ]
    finally:
        db.close()

    result = {
        "total_main_inflow": round(total_inflow, 2),  # 亿
        "inflow_count": inflow_count,
        "outflow_count": outflow_count,
        "top_inflow": top_inflow[:5],
        "top_outflow": top_outflow[:5],
        "industry_top_in": industry_top_in,
        "industry_top_out": industry_top_out,
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
    }
    if use_cache:
        cache.set("market:fund-overview", result, 60.0 if is_trading_time() else 600.0)
    return result
