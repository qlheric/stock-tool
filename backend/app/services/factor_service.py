"""多因子服务：批量加载财务/估值因子，供选股条件与评分使用。

数据源：
- financial_metric（季度财务）：ROE/毛利率/负债率/营收增速/净利增速/EPS/BPS
- valuation_daily（日度估值）：PE_TTM / PB / PS_TTM
派生：PEG = PE_TTM / 净利润增速（增速>0 时）

因子来源（权威体系）：巴菲特/芒格质量（ROE/毛利率/负债率）、彼得·林奇成长（增速/PEG）、
格雷厄姆价值（PE/PB）、Fama-French 盈利因子（ROE 近似）。
"""
import datetime as dt

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric, ValuationDaily

logger = get_logger("factor", "calc")

_VAL_INDICATORS = ("pe_ttm", "pb", "ps_ttm")
# 2026-09-15 DSH（老大报「选股器点击选股不显示内容 / 加载时间很长」）：估值取数加日期窗 ——
#   原实现 `ts_code IN (...) AND indicator IN (...)` **无日期过滤** ⇒ valuation_daily 全表
#   **7,503,223 行**（730 交易日）全进内存、ORM 物化实测 **156.5 秒**（sqlite 直查也要 11.5 s）⇒ 占整次选股 ~90%。
#   窗口语义：早于窗口的陈旧估值按「数据宁缺毋滥」返回 None（不再用几个月前的 PE/PB 判「低估值」）。
_VAL_WINDOW_DAYS = 20
_FUND_CACHE: dict = {}   # (len(ts_codes), floor) -> out；同一交易日重复调用直接命中


def _val_floor(db) -> str:
    """估值取数下限 = 表内最大 trade_date − _VAL_WINDOW_DAYS 天；无数据返回空串（SQL 里等于不过滤）。"""
    mx = db.execute(select(func.max(ValuationDaily.trade_date))).scalar() or ""
    if not mx:
        return ""
    try:
        y, m, d = (int(x) for x in str(mx)[:10].split("-"))
        return (dt.date(y, m, d) - dt.timedelta(days=_VAL_WINDOW_DAYS)).isoformat()
    except Exception:  # noqa: BLE001
        return ""


def load_fundamentals(ts_codes: list[str]) -> dict[str, dict]:
    """批量加载财务+估值因子：ts_code -> {roe, gross_margin, debt_ratio, revenue_yoy,
    profit_yoy, eps, bps, pe_ttm, pb, ps_ttm, peg}。

    每只股票取最新 report_date 的财务 + 最新 trade_date 的估值；无数据则字段为 None。
    性能：一次批量查询，全市场 5500 只内存 dict。
    """
    if not ts_codes:
        return {}
    # 新闻情绪批量加载（同批缓存）
    try:
        reset_news_cache()  # 每批股票集合不同，先复位，避免 _news_loaded 短路导致第二次加载为空
        _load_news_batch(ts_codes)
    except Exception:  # noqa: BLE001
        pass
    db = SessionLocal()
    _ck = None
    try:
        floor = _val_floor(db)
        _ck = (tuple(sorted(ts_codes)), floor)
        _hit = _FUND_CACHE.get(_ck)
        if _hit is not None:
            return _hit
        # 财务：按 ts_code 分组取最新 report_date
        fm: dict[str, dict] = {}
        rows = db.execute(
            select(FinancialMetric).where(FinancialMetric.ts_code.in_(ts_codes))
        ).scalars().all()
        for r in rows:
            cur = fm.get(r.ts_code)
            if cur is None or r.report_date > cur["report_date"]:
                fm[r.ts_code] = {
                    "report_date": r.report_date,
                    "roe": r.roe,
                    "gross_margin": r.gross_margin,
                    "debt_ratio": r.debt_ratio,
                    "revenue_yoy": r.revenue_yoy,
                    "profit_yoy": r.profit_yoy,
                    "eps": r.eps,
                    "bps": r.bps,
                }
        # 估值：每只取最新 trade_date 的 pe_ttm/pb/ps_ttm
        val: dict[str, dict] = {}
        rows = db.execute(
            select(ValuationDaily).where(
                ValuationDaily.ts_code.in_(ts_codes),
                ValuationDaily.indicator.in_(_VAL_INDICATORS),
                ValuationDaily.trade_date >= floor,   # 2026-09-15：日期窗，见文件头注释
            )
        ).scalars().all()
        for r in rows:
            cur = val.get(r.ts_code)
            if cur is None or r.trade_date > cur.get("_date", ""):
                cur = {"_date": r.trade_date}
                val[r.ts_code] = cur
            cur[r.indicator] = r.value
    finally:
        db.close()

    out: dict[str, dict] = {}
    for tc in ts_codes:
        f = fm.get(tc, {})
        v = val.get(tc, {})
        pe = v.get("pe_ttm")
        profit_yoy = f.get("profit_yoy")
        peg = None
        if pe and pe > 0 and profit_yoy and profit_yoy > 0:
            peg = round(pe / profit_yoy, 2)
        out[tc] = {
            **f,
            "pe_ttm": v.get("pe_ttm"),
            "pb": v.get("pb"),
            "ps_ttm": v.get("ps_ttm"),
            "peg": peg,
            "news_sentiment": _news_sentiment(tc),  # 最新个股新闻情绪（-100~100）
            "news_label": _news_label(tc),          # 利好/中性/利空
        }
    if _ck is not None:
        _FUND_CACHE.clear()
        _FUND_CACHE[_ck] = out
    return out


# 个股新闻情绪缓存（同批查询内复用，避免每只一次 DB 查询）
_news_cache: dict[str, tuple[float | None, str, str]] = {}
_news_loaded = False


def _load_news_batch(ts_codes: list[str]) -> None:
    """批量加载每只股票最新新闻情绪（StockNews 最新 publish_time 的 sentiment）。"""
    global _news_cache, _news_loaded
    if _news_loaded:
        return
    _news_cache = {}
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.enhance import StockNews

    db = SessionLocal()
    try:
        rows = db.execute(
            select(StockNews).where(StockNews.ts_code.in_(ts_codes))
        ).scalars().all()
        for r in rows:
            cur = _news_cache.get(r.ts_code)
            if cur is None or (r.publish_time or "") > cur[2]:
                _news_cache[r.ts_code] = (r.sentiment_score, r.sentiment_label or "中性", r.publish_time or "")
    finally:
        db.close()
    _news_loaded = True


def _news_sentiment(ts_code: str) -> float | None:
    v = _news_cache.get(ts_code)
    return v[0] if v else None


def _news_label(ts_code: str) -> str:
    v = _news_cache.get(ts_code)
    return v[1] if v else ""


def reset_news_cache() -> None:
    """清空新闻情绪缓存（换批股票前调用）。"""
    global _news_cache, _news_loaded
    _news_cache = {}
    _news_loaded = False


def factor_summary(f: dict | None) -> str:
    """因子摘要（用于条件描述/展示）。"""
    if not f:
        return ""
    parts = []
    if f.get("roe") is not None:
        parts.append(f"ROE{f['roe']:.1f}%")
    if f.get("gross_margin") is not None:
        parts.append(f"毛利{f['gross_margin']:.1f}%")
    if f.get("profit_yoy") is not None:
        parts.append(f"净利增速{f['profit_yoy']:+.1f}%")
    if f.get("pe_ttm") is not None:
        parts.append(f"PE{f['pe_ttm']:.1f}")
    if f.get("peg") is not None:
        parts.append(f"PEG{f['peg']:.2f}")
    if f.get("pb") is not None:
        parts.append(f"PB{f['pb']:.2f}")
    if f.get("debt_ratio") is not None:
        parts.append(f"负债率{f['debt_ratio']:.1f}%")
    return " · ".join(parts)
