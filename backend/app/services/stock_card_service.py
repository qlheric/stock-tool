"""个股速查卡服务：聚合"个股一页通"（基本信息/板块/行情/财务/估值/解禁/质押/龙虎榜/题材）。

数据全部来自项目现有表，无新数据源：
- 基本信息  StockBasic（symbol 精确匹配）
- 板块      StockBoard（symbol → board 新浪行业）
- 行情      KlineDaily（用 StockBasic.ts_code 匹配 KlineDaily.ts_code 取最新）
- 财务/风险 FinancialMetric（report_date 升序 → 最新一期 finance，交 detect_finance_risk）
- 估值      ValuationDaily（最新 pe_ttm / pb）
- 解禁      UnlockEvent（未来 30 天，升序，前 5）
- 质押      PledgeRatio（最新一条）
- 龙虎榜    LhbStock（近 30 天，times=条数，net=lhb_net 合计）
- 题材      ThsHot（当日 reason）

纯函数 assemble_card 不依赖数据库，可直接单测；DB 函数 get_stock_card 统一走
SessionLocal，各子查询各自 try/except 容错（某块失败置 None，不整体崩）。
"""
import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.board import StockBoard
from app.models.enhance import FinancialMetric, ValuationDaily
from app.models.kline import KlineDaily
from app.models.market_struct import LhbStock
from app.models.pledge import PledgeRatio
from app.models.stock import StockBasic
from app.models.unlock import UnlockEvent
from app.models.zt_pool import ThsHot
from app.services.finance_risk_service import detect_finance_risk
from app.services.unlock_service import unlock_risk

logger = get_logger("stock_card_service", "data")


# ---------------- 纯函数（可单测） ----------------

def assemble_card(
    basic: dict | None,
    board: str | None,
    quote: dict | None,
    finance: dict | None,
    risk: dict | None,
    valuation: dict | None,
    unlock: list[dict],
    pledge: dict | None,
    lhb: dict | None,
    ths: dict | None,
) -> dict:
    """把各数据块归一为固定结构的"个股速查卡"。

    所有入参可能为 None / 空；输出固定 10 键结构，空值统一置 None（unlock 空置 []）。
    - unlock 入参形如 [{"free_date","ratio"}, ...]，每条附 risk（unlock_risk 分级）
    - quote 形如 {"trade_date","close","pct_chg"}
    - lhb 入参形如 {"times": n, "net": x}，输出统一 times:int / net:float
    - ths 入参形如 {"reason": "..."}，输出取其 reason 作为 ths_reason
    """
    # 各单块：空 dict / 空字符串 统一归 None
    basic_out = basic if basic else None
    board_out = board or None
    quote_out = quote if quote else None
    finance_out = finance if finance else None
    risk_out = risk if risk else None
    valuation_out = valuation if valuation else None

    # 解禁：空列表 -> []；逐条附 risk 分级（>=5 高冲击 / >=3 中冲击 / >0 低冲击）
    unlock_out = []
    for item in unlock or []:
        if not isinstance(item, dict):
            continue
        unlock_out.append(
            {
                "free_date": item.get("free_date"),
                "ratio": item.get("ratio"),
                "risk": unlock_risk(item.get("ratio")),
            }
        )

    pledge_out = pledge if pledge else None

    # 龙虎榜：times 转 int，net 转 float
    if lhb:
        lhb_out = {
            "times": int(lhb.get("times") or 0),
            "net": float(lhb.get("net") or 0),
        }
    else:
        lhb_out = None

    # 题材：只取 reason 字符串
    ths_reason = (ths.get("reason") if ths else None) or None

    return {
        "basic": basic_out,
        "board": board_out,
        "quote": quote_out,
        "finance": finance_out,
        "risk": risk_out,
        "valuation": valuation_out,
        "unlock": unlock_out,
        "pledge": pledge_out,
        "lhb": lhb_out,
        "ths_reason": ths_reason,
    }


# ---------------- DB 函数 ----------------

def _normalize_symbol(symbol: str | None) -> str:
    """归一化 symbol：去前缀（sh/sz/bj）与非数字字符，只保留纯数字（如 600519）。"""
    return "".join(ch for ch in (symbol or "") if ch.isdigit())


def get_stock_card(symbol: str) -> dict:
    """按 6 位代码聚合一页通数据。找不到股票返回 {"error": "未找到股票"}。"""
    symbol = _normalize_symbol(symbol)
    if not symbol:
        return {"error": "未找到股票"}

    db = SessionLocal()
    try:
        # 1. 基本信息（按 symbol 精确匹配）
        try:
            stock = db.query(StockBasic).filter(StockBasic.symbol == symbol).first()
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡基本信息查询失败 %s: %s", symbol, exc)
            db.rollback()
            stock = None
        if stock is None:
            return {"error": "未找到股票"}

        ts_code = stock.ts_code
        basic = {
            "ts_code": stock.ts_code,
            "symbol": stock.symbol,
            "name": stock.name,
            "industry": stock.industry,
            "market": stock.market,
            "list_date": stock.list_date,
            "total_share": stock.total_share,
            "float_share": stock.float_share,
        }

        # 2. 板块（新浪行业）
        board = None
        try:
            board_row = (
                db.query(StockBoard).filter(StockBoard.symbol == symbol).first()
            )
            board = board_row.board if board_row else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡板块查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 3. 行情（KlineDaily 最新，用 StockBasic.ts_code 匹配 KlineDaily.ts_code）
        quote = None
        try:
            kline = (
                db.query(KlineDaily)
                .filter(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .first()
            )
            if kline:
                quote = {
                    "trade_date": kline.trade_date,
                    "close": kline.close,
                    "pct_chg": kline.pct_chg,
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡行情查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 4. 财务（report_date 升序全量）→ 最新一期 finance + 财务风险
        finance = None
        risk = None
        try:
            fin_rows = (
                db.query(FinancialMetric)
                .filter(FinancialMetric.ts_code == ts_code)
                .order_by(FinancialMetric.report_date.asc())
                .all()
            )
            metrics = [
                {
                    "ts_code": r.ts_code,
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
            if metrics:
                finance = metrics[-1]
                risk = detect_finance_risk(metrics)
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡财务查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 5. 估值（最新 pe_ttm / pb）
        valuation = None
        try:
            val_rows = (
                db.query(ValuationDaily)
                .filter(
                    ValuationDaily.ts_code == ts_code,
                    ValuationDaily.indicator.in_(["pe_ttm", "pb"]),
                )
                .order_by(ValuationDaily.trade_date.desc())
                .all()
            )
            pe_ttm = None
            pb = None
            for r in val_rows:
                if r.indicator == "pe_ttm" and pe_ttm is None:
                    pe_ttm = r.value
                elif r.indicator == "pb" and pb is None:
                    pb = r.value
            if pe_ttm is not None or pb is not None:
                valuation = {"pe_ttm": pe_ttm, "pb": pb}
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡估值查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 6. 解禁（未来 30 天，升序，前 5）
        unlock = []
        try:
            today = dt.date.today()
            end = today + dt.timedelta(days=30)
            unlock_rows = (
                db.query(UnlockEvent)
                .filter(
                    UnlockEvent.symbol == symbol,
                    UnlockEvent.free_date >= today.strftime("%Y-%m-%d"),
                    UnlockEvent.free_date <= end.strftime("%Y-%m-%d"),
                )
                .order_by(UnlockEvent.free_date.asc())
                .limit(5)
                .all()
            )
            unlock = [
                {"free_date": r.free_date, "ratio": r.ratio} for r in unlock_rows
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡解禁查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 7. 质押（最新一条）
        pledge = None
        try:
            pledge_row = (
                db.query(PledgeRatio)
                .filter(PledgeRatio.symbol == symbol)
                .order_by(PledgeRatio.trade_date.desc())
                .first()
            )
            if pledge_row:
                pledge = {
                    "trade_date": pledge_row.trade_date,
                    "pledge_ratio": pledge_row.pledge_ratio,
                    "pledge_mv": pledge_row.pledge_mv,
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡质押查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 8. 龙虎榜（近 30 天，times=条数，net=lhb_net 合计）
        lhb = None
        try:
            today = dt.date.today()
            start = today - dt.timedelta(days=30)
            lhb_rows = (
                db.query(LhbStock)
                .filter(
                    LhbStock.symbol == symbol,
                    LhbStock.trade_date >= start.strftime("%Y-%m-%d"),
                    LhbStock.trade_date <= today.strftime("%Y-%m-%d"),
                )
                .all()
            )
            if lhb_rows:
                net = sum(r.lhb_net or 0 for r in lhb_rows)
                lhb = {"times": len(lhb_rows), "net": round(net, 2)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡龙虎榜查询失败 %s: %s", symbol, exc)
            db.rollback()

        # 9. 题材（ThsHot 当日该 symbol 的 reason）
        ths = None
        try:
            today = dt.date.today()
            ths_row = (
                db.query(ThsHot)
                .filter(
                    ThsHot.symbol == symbol,
                    ThsHot.trade_date == today.strftime("%Y-%m-%d"),
                )
                .first()
            )
            if ths_row:
                ths = {"reason": ths_row.reason}
        except Exception as exc:  # noqa: BLE001
            logger.warning("速查卡题材查询失败 %s: %s", symbol, exc)
            db.rollback()

        return assemble_card(basic, board, quote, finance, risk, valuation, unlock, pledge, lhb, ths)
    finally:
        db.close()
