"""P1 市场结构服务：龙虎榜 / 概念热度 / 北向资金 / 连板梯队。

纯函数（aggregate_lhb / north_stats / concept_heat / group_ladder）不依赖
数据库，可直接单测；DB 函数统一走 SessionLocal（测试 monkeypatch 到内存库）。
"""
import datetime as dt
from collections import defaultdict

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.board import StockBoard
from app.models.kline import KlineDaily
from app.models.market_struct import (
    ConceptDaily,
    ConceptEvent,
    LhbInstitution,
    LhbSeat,
    LhbStock,
    NorthFlowDaily,
)

logger = get_logger("market_struct", "calc")


# ---------------- 纯函数（可单测） ----------------

def aggregate_lhb(rows: list[dict]) -> list[dict]:
    """按 (symbol, trade_date) 聚合龙虎榜净买额，合并上榜原因（同股同日多原因）。"""
    groups: dict[tuple, dict] = {}
    for r in rows:
        key = (r["symbol"], r["trade_date"])
        if key not in groups:
            g = {k: r.get(k) for k in ("symbol", "name", "trade_date", "close", "pct_chg",
                                       "market_amount", "net_ratio", "amount_ratio",
                                       "turnover_rate", "float_mv", "interpret")}
            g["lhb_net"] = 0.0
            g["lhb_buy"] = 0.0
            g["lhb_sell"] = 0.0
            g["reasons"] = []
            groups[key] = g
        g = groups[key]
        g["lhb_net"] += r.get("lhb_net") or 0.0
        g["lhb_buy"] += r.get("lhb_buy") or 0.0
        g["lhb_sell"] += r.get("lhb_sell") or 0.0
        if r.get("reason") and r["reason"] not in g["reasons"]:
            g["reasons"].append(r["reason"])
    out = list(groups.values())
    for g in out:
        g["lhb_net"] = round(g["lhb_net"], 2)
        g["lhb_buy"] = round(g["lhb_buy"], 2)
        g["lhb_sell"] = round(g["lhb_sell"], 2)
    out.sort(key=lambda x: -(x["lhb_net"] or 0.0))
    return out


def north_stats(series: list[dict]) -> dict:
    """北向序列统计：当日 / 5日 / 20日净买、历史累计、最新持股市值。"""
    if not series:
        return {"latest": None, "sum_5d": None, "sum_20d": None,
                "cum_net": None, "hold_mv": None}
    latest = series[-1]
    return {
        "latest": latest,
        "sum_5d": round(sum(s.get("net_buy") or 0.0 for s in series[-5:]), 2),
        "sum_20d": round(sum(s.get("net_buy") or 0.0 for s in series[-20:]), 2),
        "cum_net": latest.get("cum_net"),
        "hold_mv": latest.get("hold_mv"),
    }


def concept_heat(by_concept: dict[str, list[dict]]) -> list[dict]:
    """概念热度排行：每个概念按时间升序日线 → 当日/5日/20日涨跌幅。

    by_concept: {概念名: [{trade_date, close, ...} 升序]}
    返回按当日涨跌幅降序的榜单。
    """
    out = []
    for name, rows in by_concept.items():
        if len(rows) < 2 or not rows[-1].get("close") or not rows[-2].get("close"):
            continue
        code = rows[-1].get("concept_code", "")
        c = rows[-1]["close"]
        p = rows[-2]["close"]
        pct = (c / p - 1) * 100
        base5 = rows[-6]["close"] if len(rows) >= 6 and rows[-6].get("close") else rows[0]["close"]
        base20 = rows[-21]["close"] if len(rows) >= 21 and rows[-21].get("close") else rows[0]["close"]
        out.append({
            "concept_code": code,
            "concept_name": name,
            "trade_date": rows[-1]["trade_date"],
            "close": round(c, 2),
            "pct_chg": round(pct, 2),
            "pct_5d": round((c / base5 - 1) * 100, 2) if base5 else None,
            "pct_20d": round((c / base20 - 1) * 100, 2) if base20 else None,
        })
    out.sort(key=lambda x: -x["pct_chg"])
    return out


def group_ladder(heights: dict[str, int], names: dict[str, str], boards: dict[str, str]) -> list[dict]:
    """连板梯队：按连板天数分组（高度降序），ts_code → symbol。

    heights: {ts_code: 连板天数}; names: {ts_code: 名称}; boards: {6位代码: 板块}
    """
    tiers: dict[int, list[dict]] = defaultdict(list)
    for ts_code, h in heights.items():
        symbol = ts_code.split(".")[0]
        tiers[h].append({
            "symbol": symbol,
            "name": names.get(ts_code, symbol),
            "board": boards.get(symbol, ""),
        })
    out = []
    for h in sorted(tiers.keys(), reverse=True):
        stocks = sorted(tiers[h], key=lambda s: s["symbol"])
        out.append({"height": h, "count": len(stocks), "stocks": stocks})
    return out


def lhb_stats(rows: list[dict]) -> dict:
    """龙虎榜上榜后胜率统计（按 symbol+trade_date 去重后分组统计）。

    rows: lhb_stock 明细 dict（含 ret_1d/ret_2d/ret_5d/ret_10d、lhb_net、interpret）
    返回 overall / net_buy / net_sell / institution 四个分组的样本数与胜率。

    N1（2026-10-03 派单）：分母口径见返回体 —— `samples` 是 **1 日**有效样本数
    （= ret_1d 非空的行数，也是分组的入选基数），**5 日**口径的分母另由 `n_5d`
    单列；两者不可互相代入。某事某组若 `ret_5d` 全空（如新上榜尚未满 5 个交易日），
    `win_5d`/`avg_5d` 回 **None** 而非 0.0 —— 0.0 会被前端渲染成「5 日胜率 0.0%」，
    与「还没数据」语义完全相反（前端 F3 已按可空渲染）。
    """
    agg: dict[tuple, dict] = {}
    for r in rows:
        key = (r["symbol"], r["trade_date"])
        if key not in agg:
            agg[key] = r
    uniq = list(agg.values())

    buckets = {
        "overall": uniq,
        "net_buy": [r for r in uniq if (r.get("lhb_net") or 0) > 0],
        "net_sell": [r for r in uniq if (r.get("lhb_net") or 0) <= 0],
        "institution": [r for r in uniq if "机构" in (r.get("interpret") or "")],
    }

    def _stat(group: list[dict]) -> dict | None:
        base = [r for r in group if r.get("ret_1d") is not None]
        if not base:
            return None
        n = len(base)

        def _win(key: str) -> tuple[float | None, float | None, int]:
            # 分母 = 该字段非空的样本数；与 `samples`(ret_1d 基数) 不是同一个数，故一并回传 n
            have = [r for r in base if r.get(key) is not None]
            if not have:
                # 空桶：胜率/均值不可计算。返回 None，不得回 0.0（0.0 = "0% 胜率"，
                # 与"字段未回填"是两回事）。用 None 让调用方能分辨。
                return None, None, 0
            win = sum(1 for r in have if (r.get(key) or 0) > 0) / len(have) * 100
            avg = sum(r.get(key) or 0 for r in have) / len(have)
            return round(win, 1), round(avg, 2), len(have)

        win_1d, avg_1d, _ = _win("ret_1d")
        win_5d, avg_5d, n_5d = _win("ret_5d")
        return {
            "samples": n,   # 1 日口径分母（= ret_1d 非空行数）；不适用于 5 日字段
            "win_1d": win_1d,
            "avg_1d": avg_1d,
            "n_5d": n_5d,   # 5 日口径的真实分母，与 samples 是两个数
            "win_5d": win_5d,
            "avg_5d": avg_5d,
        }

    return {k: _stat(v) for k, v in buckets.items()}


# ---------------- 龙虎榜 ----------------

def get_lhb(days: int = 5) -> dict:
    """龙虎榜面板：个股净买榜 + 机构净买榜 + 活跃席位榜（最近 N 自然日）。"""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        stock_rows = (
            db.query(LhbStock)
            .filter(LhbStock.trade_date >= cutoff)
            .order_by(LhbStock.trade_date.desc())
            .all()
        )
        inst_rows = (
            db.query(LhbInstitution)
            .filter(LhbInstitution.trade_date >= cutoff)
            .order_by(LhbInstitution.trade_date.desc())
            .all()
        )
        seat_rows = (
            db.query(LhbSeat)
            .filter(LhbSeat.trade_date >= cutoff)
            .order_by(LhbSeat.trade_date.desc())
            .all()
        )
        dates = sorted({r.trade_date for r in stock_rows}, reverse=True)
        from app.services.seat_matcher import enrich_seats

        seat_dicts = enrich_seats([
            {
                "seat_name": r.seat_name, "seat_code": r.seat_code,
                "trade_date": r.trade_date, "buy_count": r.buy_count,
                "sell_count": r.sell_count, "buy_amount": r.buy_amount,
                "sell_amount": r.sell_amount, "net_amount": r.net_amount,
                "stocks": r.stocks,
            }
            for r in seat_rows
        ])
        return {
            "days": days,
            "trade_dates": dates,
            "stocks": aggregate_lhb([
                {
                    "symbol": r.symbol, "name": r.name, "trade_date": r.trade_date,
                    "close": r.close, "pct_chg": r.pct_chg, "lhb_net": r.lhb_net,
                    "lhb_buy": r.lhb_buy, "lhb_sell": r.lhb_sell,
                    "market_amount": r.market_amount, "net_ratio": r.net_ratio,
                    "amount_ratio": r.amount_ratio, "turnover_rate": r.turnover_rate,
                    "float_mv": r.float_mv, "interpret": r.interpret, "reason": r.reason,
                }
                for r in stock_rows
            ]),
            "institutions": sorted(
                [
                    {
                        "symbol": r.symbol, "name": r.name, "trade_date": r.trade_date,
                        "reason": r.reason, "close": r.close, "pct_chg": r.pct_chg,
                        "jg_buy_count": r.jg_buy_count, "jg_sell_count": r.jg_sell_count,
                        "jg_net": r.jg_net,
                    }
                    for r in inst_rows
                ],
                key=lambda x: -(x["jg_net"] or 0.0),
            ),
            "seats": sorted(
                seat_dicts,
                key=lambda x: -(x["net_amount"] or 0.0),
            ),
            "seat_disclaimer": "席位与游资对应关系来自社区整理，仅作研究参考；2026 年起部分席位被用于营销造神，请勿据此跟单。",
        }
    finally:
        db.close()


# ---------------- 涨停池明细 ----------------

def get_zt_pools(date: str | None = None) -> dict:
    """涨停池全量明细：涨停(含同花顺揭秘字段) / 炸板 / 跌停 + 情绪速算。"""
    from app.models.zt_pool import DtPool, ThsLimitUp, YztPool, ZbPool, ZtPool
    from app.services.zt_service import calc_sentiment, merge_zt_detail

    db = SessionLocal()
    try:
        if date is None:
            date = (
                db.query(ZtPool.trade_date)
                .order_by(ZtPool.trade_date.desc())
                .limit(1)
                .scalar()
            )
        if not date:
            return {"error": "无涨停池数据"}
        zt = [
            {"symbol": r.symbol, "name": r.name, "pct": r.pct, "amount": r.amount,
             "float_cap": r.float_cap, "turnover": r.turnover, "limit_days": r.limit_days or 1,
             "first_seal": r.first_seal, "last_seal": r.last_seal, "seal_fund": r.seal_fund,
             "break_times": r.break_times, "industry": r.industry}
            for r in db.query(ZtPool).filter(ZtPool.trade_date == date).all()
        ]
        ths = [
            {"symbol": r.symbol, "reason": r.reason, "board_type": r.board_type,
             "seal_rate": r.seal_rate, "high_days": r.high_days}
            for r in db.query(ThsLimitUp).filter(ThsLimitUp.trade_date == date).all()
        ]
        zb = [
            {"symbol": r.symbol, "name": r.name, "pct": r.pct, "limit_price": r.limit_price,
             "turnover": r.turnover, "break_times": r.break_times, "amplitude": r.amplitude,
             "industry": r.industry}
            for r in db.query(ZbPool).filter(ZbPool.trade_date == date).all()
        ]
        dt_rows = [
            {"symbol": r.symbol, "name": r.name, "pct": r.pct, "turnover": r.turnover,
             "seal_fund": r.seal_fund, "dt_days": r.dt_days, "open_times": r.open_times,
             "industry": r.industry}
            for r in db.query(DtPool).filter(DtPool.trade_date == date).all()
        ]
        yzt = [
            {"symbol": r.symbol, "pct": r.pct}
            for r in db.query(YztPool).filter(YztPool.trade_date == date).all()
        ]
        return {
            "trade_date": date,
            "zt": merge_zt_detail(zt, ths),
            "zb": zb,
            "dt": dt_rows,
            "sentiment": calc_sentiment(zt, zb, dt_rows, yzt),
        }
    finally:
        db.close()


# ---------------- 同花顺热点 ----------------

def get_ths_hot() -> dict:
    """当日强势股 + 同花顺人工题材归因（独家）。"""
    from app.models.zt_pool import ThsHot

    db = SessionLocal()
    try:
        trade_date = (
            db.query(ThsHot.trade_date)
            .order_by(ThsHot.trade_date.desc())
            .limit(1)
            .scalar()
        )
        if not trade_date:
            return {"items": []}
        rows = (
            db.query(ThsHot)
            .filter(ThsHot.trade_date == trade_date)
            .order_by(ThsHot.pct.desc())
            .all()
        )
        return {
            "trade_date": trade_date,
            "items": [
                {"symbol": r.symbol, "name": r.name, "pct": r.pct, "reason": r.reason,
                 "turnover": r.turnover, "amount": r.amount, "dde_net": r.dde_net,
                 "market": r.market}
                for r in rows
            ],
        }
    finally:
        db.close()


# ---------------- 龙虎榜上榜后胜率 ----------------

def get_lhb_stats(days: int = 60) -> dict:
    """龙虎榜上榜后胜率：整体 / 净买入 / 净卖出 / 机构解读 四组。"""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = (
            db.query(LhbStock)
            .filter(LhbStock.trade_date >= cutoff)
            .order_by(LhbStock.trade_date.desc())
            .all()
        )
        stats = lhb_stats([
            {
                "symbol": r.symbol, "trade_date": r.trade_date, "lhb_net": r.lhb_net,
                "interpret": r.interpret,
                "ret_1d": r.ret_1d, "ret_2d": r.ret_2d,
                "ret_5d": r.ret_5d, "ret_10d": r.ret_10d,
            }
            for r in rows
        ])
        return {"days": days, "stats": stats}
    finally:
        db.close()


def tier_promotion(today_rows: list[dict], yday_rows: list[dict]) -> dict:
    """分层晋级率：今日 N 板中由昨日 N-1 板晋级来的比例。

    rows 需含 symbol 与 limit_days。返回 {N: {promoted, base, rate}}（N>=2）。
    """
    from collections import defaultdict as _dd

    yday_by_n: dict[int, set] = _dd(set)
    for r in yday_rows:
        d = r.get("limit_days") or 0
        if d:
            yday_by_n[d].add(r.get("symbol"))
    today_by_n: dict[int, set] = _dd(set)
    for r in today_rows:
        d = r.get("limit_days") or 0
        if d:
            today_by_n[d].add(r.get("symbol"))
    out = {}
    for n in sorted(today_by_n):
        if n < 2:
            continue
        base = yday_by_n.get(n - 1) or set()
        if not base:
            continue
        promoted = len(today_by_n[n] & base)
        out[n] = {"promoted": promoted, "base": len(base), "rate": round(promoted / len(base) * 100, 1)}
    return out


# ---------------- 概念题材热度 ----------------

def get_concepts() -> dict:
    """概念热度榜：当日/5日/20日涨跌幅 + 最新驱动事件。"""
    db = SessionLocal()
    try:
        cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
        rows = (
            db.query(ConceptDaily)
            .filter(ConceptDaily.trade_date >= cutoff)
            .order_by(ConceptDaily.trade_date.asc(), ConceptDaily.id.asc())
            .all()
        )
        by_concept: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            by_concept[r.concept_name].append({
                "concept_code": r.concept_code, "trade_date": r.trade_date, "close": r.close,
            })
        heat = concept_heat(dict(by_concept))

        events = (
            db.query(ConceptEvent)
            .order_by(ConceptEvent.event_date.desc(), ConceptEvent.id.desc())
            .limit(50)
            .all()
        )
        return {
            "concept_count": len(by_concept),
            "heat_top": heat[:30],
            "heat_bottom": list(reversed(heat[-10:])),
            "events": [
                {
                    "event_date": e.event_date, "concept_name": e.concept_name,
                    "event": e.event, "leader": e.leader, "member_count": e.member_count,
                }
                for e in events
            ],
        }
    finally:
        db.close()


# ---------------- 北向资金 ----------------

def get_north(days: int = 60) -> dict:
    """北向资金面板：历史序列 + 5/20日统计。"""
    db = SessionLocal()
    try:
        rows = (
            db.query(NorthFlowDaily)
            .order_by(NorthFlowDaily.trade_date.desc())
            .limit(days)
            .all()
        )
        series = [
            {
                "trade_date": r.trade_date, "net_buy": r.net_buy,
                "buy_amount": r.buy_amount, "sell_amount": r.sell_amount,
                "cum_net": r.cum_net, "hold_mv": r.hold_mv,
                "leader_name": r.leader_name, "leader_pct": r.leader_pct,
                "idx_name": r.idx_name, "idx_pct": r.idx_pct,
            }
            for r in reversed(rows)
        ]
        return {
            "series": series,
            "stats": north_stats(series),
            "note": "2024-08 起交易所停止披露北向实时净买入，净买额多为 0；重点参考成交活跃度与持股市值趋势。",
        }
    finally:
        db.close()


# ---------------- 连板梯队 ----------------

def get_ladder() -> dict:
    """连板梯队 v2：官方涨停池为主源（含炸板率/分层晋级率/板型/涨停原因），K线识别兜底。"""
    from app.models.zt_pool import DtPool, ThsLimitUp, YztPool, ZbPool, ZtPool

    db = SessionLocal()
    try:
        trade_date = (
            db.query(ZtPool.trade_date)
            .order_by(ZtPool.trade_date.desc())
            .limit(1)
            .scalar()
        )
        if trade_date:
            zt_rows = [
                {"symbol": r.symbol, "name": r.name, "limit_days": r.limit_days or 1,
                 "pct": r.pct, "break_times": r.break_times, "first_seal": r.first_seal,
                 "seal_fund": r.seal_fund, "industry": r.industry, "turnover": r.turnover}
                for r in db.query(ZtPool).filter(ZtPool.trade_date == trade_date).all()
            ]
            ths_rows = [
                {"symbol": r.symbol, "reason": r.reason, "board_type": r.board_type,
                 "seal_rate": r.seal_rate, "high_days": r.high_days}
                for r in db.query(ThsLimitUp).filter(ThsLimitUp.trade_date == trade_date).all()
            ]
            zb_rows = [{"symbol": r.symbol} for r in db.query(ZbPool).filter(ZbPool.trade_date == trade_date).all()]
            dt_count = db.query(DtPool).filter(DtPool.trade_date == trade_date).count()
            yzt_rows = [{"symbol": r.symbol, "pct": r.pct} for r in db.query(YztPool).filter(YztPool.trade_date == trade_date).all()]
            prev_date = (
                db.query(ZtPool.trade_date)
                .filter(ZtPool.trade_date < trade_date)
                .order_by(ZtPool.trade_date.desc())
                .limit(1)
                .scalar()
            )
            yday_rows = []
            if prev_date:
                yday_rows = [
                    {"symbol": r.symbol, "limit_days": r.limit_days or 1}
                    for r in db.query(ZtPool).filter(ZtPool.trade_date == prev_date).all()
                ]
            return _ladder_from_pool(db, trade_date, zt_rows, ths_rows, zb_rows, dt_count, yzt_rows, yday_rows)

        # 兜底：官方池无数据时退回 K 线识别（旧逻辑）
        return _ladder_from_kline(db)
    finally:
        db.close()


def _ladder_from_pool(db, trade_date: str, zt_rows: list[dict], ths_rows: list[dict],
                      zb_rows: list[dict], dt_count: int, yzt_rows: list[dict],
                      yday_rows: list[dict]) -> dict:
    """由官方涨停池组装梯队（含同花顺揭秘字段合并）。"""
    from app.services.zt_service import merge_zt_detail

    merged = merge_zt_detail(zt_rows, ths_rows)
    heights = {r["symbol"]: (r.get("limit_days") or 1) for r in merged}
    names = {r["symbol"]: r.get("name") or r["symbol"] for r in merged}
    symbols = list(heights.keys())
    boards: dict[str, str] = {}
    if symbols:
        for b in db.query(StockBoard).filter(StockBoard.symbol.in_(symbols)).all():
            boards[b.symbol] = b.board
    tiers = group_ladder(heights, names, boards)
    # 把板型/涨停原因/炸板次数/封板资金并入梯队个股
    detail = {r["symbol"]: r for r in merged}
    for t in tiers:
        for s in t["stocks"]:
            d = detail.get(s["symbol"], {})
            s["board_type"] = d.get("board_type") or ""
            s["reason"] = d.get("reason") or ""
            s["break_times"] = d.get("break_times")
            s["seal_rate"] = d.get("seal_rate")
            s["first_seal"] = d.get("first_seal")
    zb_n = len(zb_rows)
    promote = None
    if yzt_rows:
        promoted = sum(1 for r in yzt_rows if (r.get("pct") or 0) >= 9.8)
        promote = round(promoted / len(yzt_rows) * 100, 1)
    return {
        "trade_date": trade_date,
        "source": "official_pool",
        "tiers": tiers,
        "stats": {
            "limit_up_count": len(zt_rows),
            "true_limit_up": len(zt_rows),
            "max_height": max(heights.values()) if heights else 0,
            "first_board_count": sum(1 for h in heights.values() if h == 1),
            "zb_count": zb_n,
            "break_rate": round(zb_n / (len(zt_rows) + zb_n) * 100, 1) if (len(zt_rows) + zb_n) else 0.0,
            "dt_count": dt_count,
            "promote_rate": promote,
            "tier_promotion": tier_promotion(zt_rows, yday_rows),
        },
    }


def _ladder_from_kline(db) -> dict:
    """K线识别的梯队（兜底，无官方池数据时用）。"""
    from app.services.emotion_service import _calc_limit_up_pool, _consecutive_limit_ups

    trade_date = (
        db.query(KlineDaily.trade_date)
        .order_by(KlineDaily.trade_date.desc())
        .limit(1)
        .scalar()
    )
    if not trade_date:
        return {"error": "无 K 线数据"}
    pool = _calc_limit_up_pool(db, trade_date)
    heights: dict[str, int] = {}
    for ts_code in pool["symbols"]:
        heights[ts_code] = _consecutive_limit_ups(db, ts_code, trade_date)
    symbols = [ts.split(".")[0] for ts in pool["symbols"]]
    boards: dict[str, str] = {}
    if symbols:
        for b in db.query(StockBoard).filter(StockBoard.symbol.in_(symbols)).all():
            boards[b.symbol] = b.board
    tiers = group_ladder(heights, pool["names"], boards)
    return {
        "trade_date": trade_date,
        "source": "kline_fallback",
        "tiers": tiers,
        "stats": {
            "limit_up_count": pool["count"],
            "true_limit_up": pool["true_count"],
            "max_height": max(heights.values()) if heights else 0,
            "first_board_count": sum(1 for h in heights.values() if h == 1),
        },
    }
