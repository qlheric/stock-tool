"""信号服务：为个股生成完整信号卡片（五维融合 + 参考价位 + 失效条件）。"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.fundflow import BigDeal, IndustryFlow
from app.models.futures_market import FuturesDaily, MarketDaily
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.north_margin import MarginDetail
from app.models.stock import StockBasic
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily
from app.services.big_deal_guard import filter_big_deals
from app.services.indicator_service import kline_to_df
from app.signals import dimensions
from app.signals.fusion import fuse
from app.signals.price_levels import calc_price_levels
from app.signals.trend import analyze_trends

logger = get_logger("signal_service", "calc")


def get_signal(ts_code: str, market_temp: float | None = None, horizon: str | None = None) -> dict | None:
    """生成个股信号卡片。返回 None 表示股票不存在或无数据。

    horizon: 持仓周期（short/short_mid/mid/mid_long/long）→ 止损 ATR 倍数分档（D8④）。
    """
    db = SessionLocal()
    try:
        stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        if stock is None:
            return None

        # ---- K线 + 指标 ----
        krows = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .limit(250)
            )
            .scalars()
            .all()
        )
        if not krows:
            return None
        klines = list(reversed(krows))

        irows = (
            db.execute(
                select(IndicatorDaily)
                .where(IndicatorDaily.ts_code == ts_code)
                .order_by(IndicatorDaily.trade_date.desc())
                .limit(250)
            )
            .scalars()
            .all()
        )
        indicators = {r.trade_date: r for r in reversed(irows)}

        latest_ind = indicators.get(klines[-1].trade_date)

        # ---- 趋势 ----
        trend = analyze_trends(kline_to_df(klines))

        # ---- 资金面数据 ----
        # 读取守卫：丢掉跨页「整段复现」的重复行（存量跨页重复 16036 行；写入侧已修）
        # 判据见 `big_deal_guard`：仅 >=50 行逐字重复的整段，同秒真多笔一律保留。
        _deal_rows = filter_big_deals(
            db,
            db.execute(
                select(BigDeal)
                .where(BigDeal.symbol == stock.symbol)
                .order_by(BigDeal.trade_time.desc())
                .limit(50)
            )
            .scalars()
            .all(),
        )
        big_deals = [
            {
                "amount": d.amount,
                "deal_type": d.deal_type or "",
                "price": d.price,
                "trade_time": d.trade_time,
            }
            for d in _deal_rows
        ]
        margin = (
            db.execute(
                select(MarginDetail)
                .where(MarginDetail.ts_code == ts_code)
                .order_by(MarginDetail.trade_date.desc())
                .limit(5)
            )
            .scalars()
            .all()
        )
        industry_flow = None
        if stock.industry:
            ind_row = (
                db.execute(select(IndustryFlow).where(IndustryFlow.industry == stock.industry))
                .scalars()
                .first()
            )
            if ind_row:
                industry_flow = {"industry": ind_row.industry, "main_net_inflow": ind_row.main_net_inflow}

        # ---- 衍生品 + 外围 ----
        today = dt.date.today().isoformat()
        week_ago = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        futures = (
            db.execute(
                select(FuturesDaily)
                .where(FuturesDaily.trade_date >= week_ago)
                .order_by(FuturesDaily.trade_date.desc())
            )
            .scalars()
            .all()
        )
        market_rows = (
            db.execute(
                select(MarketDaily)
                .where(MarketDaily.trade_date >= week_ago)
                .order_by(MarketDaily.trade_date.desc())
            )
            .scalars()
            .all()
        )
        market_map = {}
        for m in market_rows:
            market_map.setdefault(
                m.item_code,
                {
                    "item_code": m.item_code,
                    "item_name": m.item_name,
                    "pct_chg": m.pct_chg,
                    "close": m.close,
                },
            )

        # ---- 资讯 ----
        news_rows = (
            db.execute(
                select(StockNews)
                .where(StockNews.ts_code == ts_code)
                .order_by(StockNews.publish_time.desc())
                .limit(10)
            )
            .scalars()
            .all()
        )
        news_data = [
            {
                "title": n.title,
                "sentiment_score": n.sentiment_score,
                "sentiment_label": n.sentiment_label,
                "publish_time": n.publish_time,
            }
            for n in news_rows
        ]

        # ---- 财务与估值（基本面维度） ----
        fin_rows = (
            db.execute(
                select(FinancialMetric)
                .where(FinancialMetric.ts_code == ts_code)
                .order_by(FinancialMetric.report_date.desc())
                .limit(4)
            )
            .scalars()
            .all()
        )
        financial_data = [
            {
                "report_date": r.report_date,
                "eps": r.eps,
                "roe": r.roe,
                "revenue_yoy": r.revenue_yoy,
                "profit_yoy": r.profit_yoy,
                "gross_margin": r.gross_margin,
            }
            for r in fin_rows
        ]
        val_rows = db.execute(
            select(ValuationDaily)
            .where(ValuationDaily.ts_code == ts_code)
            .order_by(ValuationDaily.trade_date.desc())
            .limit(10)
        ).scalars().all()
        valuation_data = {}
        for r in val_rows:
            if r.indicator not in valuation_data:
                valuation_data[r.indicator] = {"trade_date": r.trade_date, "value": r.value}

        # ---- 五维评估 ----
        stock_info = {"symbol": stock.symbol, "name": stock.name, "industry": stock.industry}
        dims = {
            "technical": dimensions.evaluate_technical(klines, indicators),
            "fund": dimensions.evaluate_fund(stock_info, big_deals, margin, industry_flow),
            "news": dimensions.evaluate_news(stock_info, news_data),
            "futures": dimensions.evaluate_futures(futures),
            "market": dimensions.evaluate_market(market_map),
            "fundamental": dimensions.evaluate_fundamental(financial_data, valuation_data),
        }

        fused = fuse(dims, market_temp=market_temp)

        # ---- 参考价位 ----
        levels = calc_price_levels(klines, latest_ind, horizon=horizon or "mid")

        # ---- 失效条件 ----
        invalidate = _build_invalidate(klines, levels)

        return {
            "ts_code": ts_code,
            "symbol": stock.symbol,
            "name": stock.name,
            "trade_date": klines[-1].trade_date,
            "trend": trend,
            "signal": fused,
            "levels": levels,
            "invalidate": invalidate,
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()


def _build_invalidate(klines: list, levels: dict) -> str:
    """构建信号失效条件。"""
    conds = []
    if levels.get("stop"):
        conds.append(f"跌破止损位 {levels['stop']}")
    if levels.get("resistance"):
        conds.append(f"突破压力位 {levels['resistance']} 后趋势转多")
    return "；".join(conds) if conds else "暂无明确失效条件"
