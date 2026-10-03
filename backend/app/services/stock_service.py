"""个股分析服务：K线 / 指标 / 资金 / 基础信息聚合。"""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.fundflow import BigDeal
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.north_margin import MarginDetail
from app.models.stock import StockBasic
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily
from app.services.big_deal_guard import filter_big_deals
from app.services.indicator_service import get_indicator_series, kline_to_df
from app.signals.trend import analyze_trends
from app.utils.stock_code import symbol_to_ts_code

logger = get_logger("stock_service", "data")

# 个股分析页展示的指标
MAIN_INDICATORS = ["ma5", "ma10", "ma20", "ma60", "boll_upper", "boll_mid", "boll_lower"]


def resolve_ts_code(keyword: str) -> str | None:
    """根据 6 位代码/名称/ts_code 解析股票。"""
    keyword = keyword.strip()
    if not keyword:
        return None
    db = SessionLocal()
    try:
        if len(keyword) == 6 and keyword.isdigit():
            ts_code = symbol_to_ts_code(keyword)
            row = db.get(StockBasic, ts_code) if False else (
                db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
            )
            if row:
                return ts_code
        # 按名称模糊匹配
        row = (
            db.execute(select(StockBasic).where(StockBasic.name.like(f"%{keyword}%")))
            .scalars()
            .first()
        )
        return row.ts_code if row else None
    finally:
        db.close()


def search_stocks(keyword: str, limit: int = 10) -> list[dict]:
    """搜索股票（代码前缀或名称模糊）。"""
    keyword = keyword.strip()
    db = SessionLocal()
    try:
        query = db.query(StockBasic).filter(StockBasic.is_active == 1)
        if keyword.isdigit():
            query = query.filter(StockBasic.symbol.like(f"{keyword}%"))
        else:
            query = query.filter(StockBasic.name.like(f"%{keyword}%"))
        rows = query.limit(limit).all()
        return [
            {"ts_code": r.ts_code, "symbol": r.symbol, "name": r.name, "industry": r.industry}
            for r in rows
        ]
    finally:
        db.close()


def _main_fund_fallback(symbol: str) -> list[dict]:
    """大单数据缺失时，用主力资金信息兜底（当日/5日净流入）。

    返回与 fund 同构的记录（trade_time 用统计口径时间）。
    """
    import datetime as dt

    from app.collectors.spot_adapter import fetch_spot

    try:
        spot = fetch_spot(require_fund=True)
        for s in spot:
            if s.get("symbol") == symbol:
                main_today = round((s.get("main_net_inflow") or 0) * 1e4, 2)
                main_5d = round((s.get("main_net_5d") or 0) * 1e4, 2)
                return [
                    {
                        "trade_time": f"{dt.date.today().isoformat()} 15:00:00",
                        "price": s.get("price"),
                        "vol": None,
                        "amount": main_today,
                        "deal_type": "主力净流入" if main_today >= 0 else "主力净流出",
                    },
                    {
                        "trade_time": f"{dt.date.today().isoformat()} 15:00:00",
                        "price": s.get("price"),
                        "vol": None,
                        "amount": main_5d,
                        "deal_type": "5日主力净流入" if main_5d >= 0 else "5日主力净流出",
                    },
                ]
        return []
    except Exception as exc:  # noqa: BLE001
        logger.warning("主力资金兜底失败 %s: %s", symbol, exc)
        return []


def _f(v) -> float | None:
    try:
        if v is None or str(v).strip() in ("", "-", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _quote_today(symbol: str) -> dict:
    """查当日行情（价格/涨跌幅）。腾讯主源，新浪兜底（基础行情）。"""
    from app.collectors.spot_adapter import fetch_spot

    try:
        # 当日行情只需基础字段，腾讯失败可降级新浪
        spot = fetch_spot(require_fund=False)
        for s in spot:
            if s.get("symbol") == symbol:
                return {"price": s.get("price"), "pct_chg": s.get("pct_chg")}
        return {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("当日行情查询失败 %s: %s", symbol, exc)
        return {}


def get_analysis(ts_code: str, kline_limit: int = 250) -> dict:
    """个股全景分析：基础信息 + K线 + 指标 + 资金。"""
    db = SessionLocal()
    try:
        stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        if stock is None:
            return {"stock": None}

        # K线（升序）
        klines = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .limit(kline_limit)
            )
            .scalars()
            .all()
        )
        klines = list(reversed(klines))
        kline_data = [
            {
                "trade_date": r.trade_date,
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "vol": r.vol,
                "amount": r.amount,
                "pct_chg": r.pct_chg,
            }
            for r in klines
        ]

        # 多周期趋势（日/周/月 + 共振）
        trend = analyze_trends(kline_to_df(klines))

        # 指标序列（新→旧，与K线同序处理）
        indicator_rows = (
            db.execute(
                select(IndicatorDaily)
                .where(IndicatorDaily.ts_code == ts_code)
                .order_by(IndicatorDaily.trade_date.desc())
                .limit(kline_limit)
            )
            .scalars()
            .all()
        )
        indicators = [r for r in reversed(indicator_rows)]

        # 最近资金（大单）
        # 读取守卫：丢掉跨页「整段复现」的重复行（存量跨页重复 16036 行；写入侧已修）
        big_deals = filter_big_deals(
            db,
            db.execute(
                select(BigDeal)
                .where(BigDeal.symbol == stock.symbol)
                .order_by(BigDeal.trade_time.desc())
                .limit(20)
            )
            .scalars()
            .all(),
        )
        fund = [
            {
                "trade_time": r.trade_time,
                "price": r.price,
                "vol": r.vol,
                "amount": r.amount,
                "deal_type": r.deal_type,
            }
            for r in big_deals
        ]

        # 主力资金兜底：大单缺失时用腾讯快照当日/5日主力净流入（全市场覆盖）
        if not fund:
            fund = _main_fund_fallback(stock.symbol)

        # 最近融资融券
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
        margin_data = [
            {
                "trade_date": r.trade_date,
                "margin_balance": r.margin_balance,
                "margin_buy": r.margin_buy,
                "short_balance": r.short_balance,
            }
            for r in margin
        ]

        # 新闻（含情感）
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
                "title": r.title,
                "summary": (r.summary or "")[:120],
                "source": r.source,
                "publish_time": r.publish_time,
                "sentiment_label": r.sentiment_label,
                "sentiment_score": r.sentiment_score,
            }
            for r in news_rows
        ]

        # 财务指标（最新）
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
        financial = [
            {
                "report_date": r.report_date,
                "eps": r.eps,
                "bps": r.bps,
                "roe": r.roe,
                "revenue_yoy": r.revenue_yoy,
                "profit_yoy": r.profit_yoy,
                "gross_margin": r.gross_margin,
                "debt_ratio": r.debt_ratio,
            }
            for r in fin_rows
        ]

        # 估值（最新 PE/PB）
        val_rows = db.execute(
            select(ValuationDaily)
            .where(ValuationDaily.ts_code == ts_code)
            .order_by(ValuationDaily.trade_date.desc())
            .limit(10)
        ).scalars().all()
        valuation = {}
        for r in val_rows:
            if r.indicator not in valuation:
                valuation[r.indicator] = {"trade_date": r.trade_date, "value": r.value}

        # 所属板块（新浪行业映射）
        from app.services.board_service import get_board

        board = get_board(stock.symbol)

        # 当日涨跌（腾讯快照，全市场覆盖）
        quote = _quote_today(stock.symbol)

        # 赚钱效应（新增选股指标）
        from app.services.profit_effect_service import calc_profit_effect

        profit_effect = calc_profit_effect(ts_code)

        return {
            "stock": {
                "ts_code": stock.ts_code,
                "symbol": stock.symbol,
                "name": stock.name,
                "industry": board or stock.industry or "",  # 板块优先（新浪行业），空则回落 industry
                "market": stock.market,
                "list_date": stock.list_date,
                "pct_chg": quote.get("pct_chg"),
                "close": quote.get("price"),
            },
            "klines": kline_data,
            "indicators": indicators,
            "trend": trend,
            "fund": fund,
            "margin": margin_data,
            "news": news_data,
            "financial": financial,
            "valuation": valuation,
            "profit_effect": profit_effect,
        }
    finally:
        db.close()
