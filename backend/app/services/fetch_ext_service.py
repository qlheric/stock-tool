"""资金 / 衍生品 / 国际市场采集服务（供脚本与调度器共用）。"""
import datetime as dt

from app.collectors.fund_adapter import FundAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.futures_market import MarketDaily
from app.services.ingest_ext import (
    upsert_big_deals,
    upsert_futures_daily,
    upsert_industry_flows,
    upsert_margin_details,
    upsert_market_daily,
    upsert_north_holds,
    upsert_north_summaries,
)
from app.utils.trade_calendar import last_trade_day  # noqa: F401（供外部使用）

logger = get_logger("fetch_ext", "data")

# 股指期货品种 → 对应现货指数（用于基差计算）
FUTURES_INDEX_MAP = {
    "IF0": ("000300.SH", "sh000300"),  # 沪深300
    "IC0": ("000905.SH", "sh000905"),  # 中证500
    "IH0": ("000016.SH", "sh000016"),  # 上证50
    "IM0": ("000852.SH", "sh000852"),  # 中证1000
}

# 国际市场项目配置：
# - 美股指数：(新浪代码, 内部代码, 名称) -> index_us_stock_sina
# - 港股指数：(新浪代码, 内部代码, 名称, "hk") -> stock_hk_index_daily_sina
MARKET_ITEMS = [
    (".INX", "sp500", "标普500", "us"),
    (".IXIC", "nasdaq", "纳斯达克", "us"),
    (".DJI", "dow", "道琼斯", "us"),
    ("HSI", "hsci", "恒生指数", "hk"),
    ("HSTECH", "hstech", "恒生科技", "hk"),
]


def update_big_deals() -> int:
    """大单成交明细入库。"""
    adapter = FundAdapter()
    records = adapter.get_big_deals()
    db = SessionLocal()
    try:
        res = upsert_big_deals(db, records)  # 2026-10-03 A2：返回值改 dict（deleted/inserted）
        logger.info(
            "大单成交入库：源 %d 条（删 %d 插 %d）",
            len(records), res["deleted"], res["inserted"],
        )
        return res["inserted"]
    finally:
        db.close()


def update_industry_flows() -> int:
    """行业资金流入库。"""
    adapter = FundAdapter()
    records = adapter.get_industry_flows()
    db = SessionLocal()
    try:
        n = upsert_industry_flows(db, records)
        logger.info("行业资金流入库：%d 条（新 %d）", len(records), n)
        return n
    finally:
        db.close()


def update_north_summary() -> int:
    """北向资金汇总入库。"""
    adapter = FundAdapter()
    records = adapter.get_north_summary()
    db = SessionLocal()
    try:
        n = upsert_north_summaries(db, records)
        logger.info("北向汇总入库：%d 条（新 %d）", len(records), n)
        return n
    finally:
        db.close()


def update_north_holds(limit: int = 200) -> int:
    """北向个股持股入库（前 N 只，按库中顺序）。"""
    from app.models.stock import StockBasic

    db = SessionLocal()
    try:
        stocks = db.query(StockBasic).filter(StockBasic.is_active == 1).limit(limit).all()
    finally:
        db.close()

    adapter = FundAdapter()
    total = 0
    for stock in stocks:
        try:
            records = adapter.get_north_hold(stock.symbol)
            if records:
                db = SessionLocal()
                try:
                    total += upsert_north_holds(db, records)
                finally:
                    db.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("北向持股失败 %s: %s", stock.symbol, exc)
    logger.info("北向个股持股完成：%d 只，新 %d 条", len(stocks), total)
    return total


def update_margin(trade_date: str = "") -> int:
    """融资融券明细入库。

    融资融券数据 T+1 发布，默认从最近交易日向前最多回退 5 天找有数据的日期。

    A3（2026-10-03）两处改动：
    ①**三所任一取数失败 ⇒ 当日不落库**。原实现 `get_margin_detail` 只 WARNING 就把残缺
      结果拼进 records，此处见非空即入库 ⇒ DB 里出现「SH 0 / SZ 1848 / BJ 253」这种
      半残日（08-26 实证）被当成完整一天，且 `upsert_margin_details` 只插不改 ⇒ 永不回补。
      选择「不落库」而非「落库标 partial=1」：MarginDetail 表无 partial 列（改模型超出本单
      点名文件范围），且丢弃后重跑即可补全 —— 残缺行一旦入库反而更贵。
    ②**去掉 `break`，候选日逐个补齐**。原实现补到一个有数据的日期就 break，更早的缺口
      （如 08-26）永远不会被这一轮碰到。`upsert_margin_details` 是 insert-only 幂等，
      重复跑已入库的日期是空操作，代价仅每天 3 次交易所接口调用。
    """
    from app.utils.trade_calendar import get_trade_calendar

    adapter = FundAdapter()
    db = SessionLocal()
    total = 0
    try:
        if trade_date:
            candidates = [trade_date]
        else:
            cal = sorted(get_trade_calendar())
            today = dt.date.today().isoformat()
            candidates = [d for d in cal if d <= today][-5:][::-1]

        for d in candidates:
            records, status = adapter.get_margin_detail(d)
            failed = [k for k, v in status.items() if not v]
            if failed:
                logger.error(
                    "融资融券 %s 三所中 %d 所取数失败（%s）⇒ **当日不落库**"
                    "（避免残缺一天冒充完整数据、且入库后永不回补）",
                    d, len(failed), ",".join(failed),
                )
                # 2026-12-10（b25，老大批「按你推荐处理」）**停推**：
                # margin_detail 自 2026-10-08 起已停 2 个月，且**全仓无业务消费方**
                # （只有本适配器自身读写）⇒ 每天推送但无人使用。保留上面的 ERROR 日志。
                # 若将来接入消费方，把下面 push 段取消注释即可。
                # from app.services.push_service import push_message
                # push_message(
                #     "融资融券取数部分失败",
                #     f"{d} 三所中 {len(failed)} 所失败（{','.join(failed)}），当日**未落库**。",
                # )
                continue
            if records:
                n = upsert_margin_details(db, records)
                total += n
                logger.info("融资融券入库（%s）：%d 条（新 %d）", d, len(records), n)
            else:
                logger.info("融资融券 %s 无数据（可能未发布或非交易日），继续看更早日期", d)
    finally:
        db.close()
    logger.info("融资融券采集完成：共 %d 条", total)
    return total


def update_futures(days: int = 30) -> int:
    """股指期货主连入库（近 N 天），并计算基差与升贴水率。

    基差口径：期货收盘价 - 现货指数收盘价（新浪主连不提供结算价）。
    先保证现货指数 K 线在库，再计算。
    """
    from app.collectors.akshare_adapter import AkshareAdapter
    from sqlalchemy import func

    from app.models.kline import KlineDaily
    from app.services.ingest import upsert_kline_daily

    start = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y-%m-%d")
    adapter = FundAdapter()
    kline_adapter = AkshareAdapter()
    db = SessionLocal()
    total = 0
    try:
        # 1. 现货指数 K 线（基差计算的数据基础）
        for fut_code, (index_code, sina_symbol) in FUTURES_INDEX_MAP.items():
            idx_records = kline_adapter.get_index_daily(sina_symbol, start)
            if idx_records:
                upsert_kline_daily(db, index_code, idx_records)
                logger.info("现货指数 %s(%s) 入库 %d 条", index_code, sina_symbol, len(idx_records))

        # 2. 期货主连 + 基差
        for fut_code, (index_code, _sina_symbol) in FUTURES_INDEX_MAP.items():
            records = adapter.get_futures_main(fut_code, start)
            for rec in records:
                d = rec["trade_date"]
                spot = (
                    db.query(func.max(KlineDaily.close))
                    .filter(
                        KlineDaily.ts_code == index_code,
                        KlineDaily.trade_date <= d,
                    )
                    .scalar()
                )
                fut_close = rec.get("close") or rec.get("settle")
                if spot and fut_close:
                    rec["basis"] = round(fut_close - spot, 2)
                    rec["premium_rate"] = round((fut_close - spot) / spot * 100, 4)
                else:
                    rec["basis"] = None
                    rec["premium_rate"] = None
            total += upsert_futures_daily(db, records)
            logger.info("期货 %s 入库 %d 条", fut_code, len(records))
    finally:
        db.close()
    logger.info("股指期货入库完成：共 %d 条", total)
    return total


def update_market(days: int = 30) -> int:
    """国际市场日度入库（美股/港股指数 + 外汇快照）。"""
    from app.collectors.akshare_adapter import AkshareAdapter

    start = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y-%m-%d")
    adapter = FundAdapter()
    kline_adapter = AkshareAdapter()
    db = SessionLocal()
    total = 0
    try:
        # 美股/港股指数（新浪）
        for symbol, code, name, kind in MARKET_ITEMS:
            if kind == "us":
                records = adapter.get_us_index(symbol, code, name, start)
            else:  # hk
                records = adapter.get_hk_index(symbol, code, name, start)
            total += upsert_market_daily(db, records)
            logger.info("国际市场 %s(%s) 入库 %d 条", name, code, len(records))
        # 外汇实时（作为今日快照，用历史昨日价补算涨跌幅）
        records = adapter.get_fx_spot()
        for rec in records:
            prev = (
                db.query(MarketDaily.close)
                .filter(
                    MarketDaily.item_code == rec["item_code"],
                    MarketDaily.trade_date < rec["trade_date"],
                )
                .order_by(MarketDaily.trade_date.desc())
                .first()
            )
            if prev and prev[0] is not None and rec.get("close"):
                rec["pct_chg"] = round((rec["close"] / prev[0] - 1) * 100, 4)
        total += upsert_market_daily(db, records)
        logger.info("外汇快照入库 %d 条", len(records))
    finally:
        db.close()
    logger.info("国际市场入库完成：共 %d 条", total)
    return total
