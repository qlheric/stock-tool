"""大盘服务：指数行情 / 市场温度计 / 涨跌分布 / 外围联动。

数据源（已验证可用）：
- 新浪指数实时:     ak.stock_zh_index_spot_sina()   （含上证/深成/创业板等全部指数）
- 乐咕乐股活跃度:   ak.stock_market_activity_legu() （涨跌家数/涨停跌停/活跃度）
- 国际/期货:        本库 market_daily / futures_daily 表（步骤4已入库）
"""
import datetime as dt

import akshare as ak

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.futures_market import FuturesDaily, MarketDaily

logger = get_logger("market_service", "data")

# 主要指数代码（新浪）
MAIN_INDEXES = {
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
    "sh000688": "科创50",
    "sh000300": "沪深300",
    "sh000016": "上证50",
    "sh000905": "中证500",
}


@retry(max_tries=3)
def _get_index_spot() -> dict:
    """新浪指数实时快照（主源）。失败/为空自动切腾讯备用源（qt.gtimg.cn，~50ms）。"""
    try:
        df = ak.stock_zh_index_spot_sina()
        result = {}
        for _, row in df.iterrows():
            code = str(row["代码"])
            result[code] = {
                "code": code,
                "name": str(row["名称"]),
                "close": float(row["最新价"]),
                "change": float(row["涨跌额"]),
                "pct_chg": float(row["涨跌幅"]),
                "open": float(row["今开"]),
                "high": float(row["最高"]),
                "low": float(row["最低"]),
                "volume": float(row["成交量"]),
                "amount": float(row["成交额"]),
            }
        if result:
            return result
        logger.warning("新浪指数实时返回为空，切腾讯备用源")
    except Exception as exc:  # noqa: BLE001
        logger.warning("新浪指数实时获取失败(%s)，切腾讯备用源", exc)
    return _get_index_spot_tx()


def _get_index_spot_tx() -> dict:
    """腾讯备用源：主要指数实时行情（qt.gtimg.cn，单次请求 ~50ms）。"""
    from app.collectors.tencent_quote_adapter import TencentQuoteAdapter

    quotes = TencentQuoteAdapter().get_quotes(list(MAIN_INDEXES.keys()))
    result = {}
    for q in quotes:
        code = q.get("key") or q.get("symbol")
        if not code:
            continue
        result[code] = {
            "code": code,
            "name": q.get("name", ""),
            "close": q.get("close"),
            "change": q.get("change"),
            "pct_chg": q.get("pct_chg"),
            "open": q.get("open"),
            "high": q.get("high"),
            "low": q.get("low"),
            "volume": q.get("volume"),
            "amount": q.get("amount"),
            "source": "tx",
        }
    return result


def _get_market_activity() -> dict:
    """乐咕乐股市场活跃度（涨跌家数/涨停跌停/活跃度）。

    乐咕盘中返回 "No tables found"（外源未就绪，收盘后正常）——因此：
    - **盘中（9:15-15:05）：直接用腾讯全市场快照统计**（_activity_from_spot，90s 缓存，
      涨跌 ±0.5% / 涨停跌停 ±9.8%，与早盘宝竞价信号同口径，实时性比乐咕更好）；
    - 非交易时段：乐咕优先（数据完整），失败才降级快照统计。
    """
    from app.core.cache import is_trading_time

    if is_trading_time():
        return _activity_from_spot()
    try:
        df = ak.stock_market_activity_legu()
        data = {str(row["item"]): row["value"] for _, row in df.iterrows()}
        if data:
            return data
    except Exception as exc:  # noqa: BLE001
        logger.warning("乐咕活跃度获取失败(%s)，降级腾讯快照统计", exc)
    return _activity_from_spot()


def _activity_from_spot() -> dict:
    """腾讯全市场快照统计涨跌分布（乐咕降级源，独立 90s 缓存防反复拉全市场）。

    口径与早盘宝 _auction_signal 一致：涨跌 ±0.5%、涨停/跌停 ±9.8%（近似，20cm 板不精确）。
    """
    from app.core.cache import cache

    cached = cache.get("market:activity_spot")
    if cached is not None:
        return cached

    try:
        from app.collectors.spot_adapter import fetch_spot

        spot = fetch_spot(require_fund=False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("腾讯快照也失败，涨跌分布降级为空: %s", exc)
        return {}

    if not spot:
        return {}

    ups = downs = flats = limit_up = limit_down = 0
    for s in spot:
        if s.get("is_stale"):
            continue
        pct = s.get("pct_chg")
        if pct is None:
            continue
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            continue
        if pct > 0.5:
            ups += 1
        elif pct < -0.5:
            downs += 1
        else:
            flats += 1
        if pct >= 9.8:
            limit_up += 1
        if pct <= -9.8:
            limit_down += 1

    result = {
        "上涨": ups, "下跌": downs, "平盘": flats,
        "涨停": limit_up, "跌停": limit_down,
        "统计时间": dt.datetime.now().strftime("%H:%M"),
    }
    cache.set("market:activity_spot", result, 90.0)  # 交易时段 90s 缓存，避免每次刷新拉全市场
    return result


def get_overview(use_cache: bool = True) -> dict:
    """大盘总览：主要指数 + 市场情绪 + 温度计（TTL 缓存）。

    容错（2026-08-28 修复"数据源失败"）：
    - 乐咕活跃度失败 → 空 breadth（温度计中性值），总览仍返回；
    - 新浪指数获取失败 → 若有过期缓存则降级返回旧数据，避免页面报错。
    """
    from app.core.cache import cache, realtime_ttl

    if use_cache:
        cached = cache.get("market:overview")
        if cached is not None:
            return cached

    try:
        spot = _get_index_spot()
    except Exception as exc:  # noqa: BLE001
        stale = cache.get_stale("market:overview")
        if stale is not None:
            logger.warning("新浪指数获取失败，降级返回过期缓存: %s", exc)
            return stale
        raise

    activity = _get_market_activity()

    indexes = []
    for code, name in MAIN_INDEXES.items():
        if code in spot:
            indexes.append(spot[code])

    # 涨跌分布（安全转换：乐咕 value 是 float 如 3437.0，int("3437.0") 会 ValueError → 用 float 中转）
    def _si(v, default: int = 0) -> int:
        try:
            return int(float(str(v).replace(",", "").strip()))
        except (TypeError, ValueError):
            return default

    breadth = {
        "up": _si(activity.get("上涨")),
        "down": _si(activity.get("下跌")),
        "flat": _si(activity.get("平盘")),
        "limit_up": _si(activity.get("涨停")),
        "limit_down": _si(activity.get("跌停")),
        "suspended": _si(activity.get("停牌")),
        "activity": _to_float(activity.get("活跃度", 0)),  # 换手活跃度 %
        "stat_time": str(activity.get("统计时间", "")),
    }

    temperature = _calc_temperature(indexes, breadth)

    # 交易日状态（2026-08-29）：非交易日主页直接显示"非交易日"，不摆过期行情
    from app.utils.trade_calendar import is_trade_day, last_trade_day, next_trade_day

    result = {
        "indexes": indexes,
        "breadth": breadth,
        "temperature": temperature,
        "is_trade_day": is_trade_day(),
        "trade_date": last_trade_day(),
        "next_trade_date": next_trade_day(),
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
    }
    if use_cache:
        cache.set("market:overview", result, realtime_ttl())
    return result


def _to_float(value) -> float:
    """'44.59%' -> 44.59；'--'/None -> 0。"""
    if value is None:
        return 0.0
    try:
        return float(str(value).replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _calc_temperature(indexes: list[dict], breadth: dict) -> dict:
    """市场温度计 0-100。

    维度与权重（可调）：
    - 指数涨跌：上证/深成/创业板平均涨跌幅映射 40%
    - 涨跌家数比：上涨占比 30%
    - 涨停跌停比：20%
    - 活跃度：换手活跃度 10%
    """
    # 1. 指数表现（-2% ~ +2% 映射 0~100）
    pcts = [i["pct_chg"] for i in indexes if i.get("pct_chg") is not None]
    avg_pct = sum(pcts) / len(pcts) if pcts else 0
    idx_score = max(0, min(100, (avg_pct + 2) / 4 * 100))

    # 2. 涨跌家数比
    total = breadth["up"] + breadth["down"] + breadth["flat"]
    up_ratio = breadth["up"] / total if total else 0.5
    breadth_score = up_ratio * 100

    # 3. 涨停跌停比（涨停/(涨停+跌停)，无跌停计满分，无涨停计低分）
    lu, ld = breadth["limit_up"], breadth["limit_down"]
    if lu + ld > 0:
        limit_score = lu / (lu + ld) * 100
    else:
        limit_score = 50

    # 4. 活跃度（乐咕"活跃度"为 0-100 尺度，直接使用）
    activity_score = max(0, min(100, breadth["activity"]))

    score = round(
        0.40 * idx_score + 0.30 * breadth_score + 0.20 * limit_score + 0.10 * activity_score,
        1,
    )

    # 分级：进攻 / 震荡偏强 / 震荡 / 震荡偏弱 / 防守
    if score >= 70:
        level, label = "进攻", "进攻市"
    elif score >= 55:
        level, label = "震荡偏强", "震荡偏强"
    elif score >= 45:
        level, label = "震荡", "震荡市"
    elif score >= 30:
        level, label = "震荡偏弱", "震荡偏弱"
    else:
        level, label = "防守", "防守市"

    return {
        "score": score,
        "level": level,
        "label": label,
        "detail": {
            "index_score": round(idx_score, 1),
            "breadth_score": round(breadth_score, 1),
            "limit_score": round(limit_score, 1),
            "activity_score": round(activity_score, 1),
        },
    }


def get_realtime_quotes(symbols: str = "") -> dict:
    """轻量实时行情（2s 滚动用）：默认主页 7 指数 + 全部自选；symbols 指定则只拉指定。

    symbols：逗号分隔的 6 位代码（个股页用）。
    容错：腾讯 qt 失败/为空 → 新浪 hq 兜底（hq.sinajs.cn）。
    """
    import datetime as dt_now

    from app.collectors.tencent_quote_adapter import TencentQuoteAdapter, normalize_code

    db = SessionLocal()
    try:
        if symbols:
            codes = [s.strip() for s in symbols.split(",") if s.strip()]
        else:
            codes = list(MAIN_INDEXES.keys())
            from app.models.watch import WatchItem
            watch = db.query(WatchItem).all()
            codes += [w.symbol for w in watch]
        quotes = TencentQuoteAdapter().get_quotes(codes)
        if not quotes:
            from app.collectors.sina_realtime_adapter import SinaRealtimeAdapter

            sina_quotes = SinaRealtimeAdapter().get_ashare_quotes([normalize_code(c) for c in codes])
            if sina_quotes:
                logger.warning("腾讯实时行情失败/为空，新浪 hq 兜底 %d 只", len(sina_quotes))
                quotes = sina_quotes
        return {"quotes": quotes, "ts": dt_now.datetime.now().strftime("%H:%M:%S")}
    finally:
        db.close()


def get_external() -> dict:
    """外围联动面板：国际市场（美股/港股实时优先）+ 股指期货基差。

    实时源（新浪 hq，随美股/港股开盘滚动）失败时降级 MarketDaily 日线收盘。
    """
    db = SessionLocal()
    try:
        # 1) 实时行情（美股 3 + 港股 2，一次请求）
        realtime: dict = {}
        try:
            from app.collectors.sina_realtime_adapter import SinaRealtimeAdapter

            realtime = SinaRealtimeAdapter().get_index_quotes()
        except Exception as exc:  # noqa: BLE001
            logger.warning("外围实时行情失败，降级日线: %s", exc)

        today = dt.date.today().isoformat()
        market_rows = (
            db.query(MarketDaily)
            .filter(MarketDaily.trade_date >= (dt.date.today() - dt.timedelta(days=7)).isoformat())
            .order_by(MarketDaily.trade_date.desc())
            .all()
        )
        market = {}
        for r in market_rows:
            market.setdefault(r.item_code, {"item_name": r.item_name, "records": []})
            market[r.item_code]["records"].append(
                {"trade_date": r.trade_date, "close": r.close, "pct_chg": r.pct_chg}
            )
        market_summary: dict[str, dict] = {}
        source = "daily"
        update_time = ""
        # 实时优先，缺失项用日线补
        for code, v in market.items():
            if v["records"]:
                market_summary[code] = {"item_name": v["item_name"], **v["records"][0]}
        for code, q in realtime.items():
            market_summary[code] = {
                "item_name": q["name"],
                "trade_date": q.get("time") or today,
                "close": q["close"],
                "change": q.get("change"),
                "pct_chg": q["pct_chg"],
                "source": "realtime",
            }
            source = "realtime"
            # 更新时间优先取美股标准时间戳（港股字段解析不稳定）
            if not update_time and code in ("sp500", "nasdaq", "dow"):
                update_time = q.get("time") or update_time

        # 股指期货最近一天基差
        futures_rows = (
            db.query(FuturesDaily)
            .filter(FuturesDaily.trade_date >= (dt.date.today() - dt.timedelta(days=7)).isoformat())
            .order_by(FuturesDaily.trade_date.desc())
            .all()
        )
        futures = {}
        for r in futures_rows:
            futures.setdefault(r.fut_code, r)
        futures_summary = {
            code: {
                "trade_date": r.trade_date,
                "close": r.close,
                "basis": r.basis,
                "premium_rate": r.premium_rate,
                "open_interest": r.open_interest,
            }
            for code, r in futures.items()
        }

        return {
            "market": market_summary,
            "futures": futures_summary,
            "source": source,
            "update_time": update_time,
        }
    finally:
        db.close()
