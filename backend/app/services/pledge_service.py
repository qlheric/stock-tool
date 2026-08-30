"""P2 排雷：股权质押风险服务。

纯函数 pledge_risk / pledge_warnings 不依赖数据库，可直接单测；
DB 函数统一走 app.core.database.SessionLocal（测试时可 monkeypatch）。
"""
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.pledge import PledgeDetail, PledgeProfile, PledgeRatio

logger = get_logger("pledge_service", "data")


# ---------------- 纯函数（可单测） ----------------

def pledge_risk(ratio: float | None) -> str:
    """质押比例 → 风险等级。

    None→"未知"；>=50→"极高风险"；>=30→"高风险"；>=20→"中风险"；>=10→"低风险"；否则"安全"。
    """
    if ratio is None:
        return "未知"
    try:
        ratio = float(ratio)
    except (TypeError, ValueError):
        return "未知"
    if ratio >= 50:
        return "极高风险"
    if ratio >= 30:
        return "高风险"
    if ratio >= 20:
        return "中风险"
    if ratio >= 10:
        return "低风险"
    return "安全"


def pledge_warnings(rows: list[dict]) -> dict:
    """全市场质押风险聚合。

    rows: pledge_ratio 行列表（dict，含 pledge_ratio 字段，可能为 None）。
    返回 {"total": 总行数, "high_count": >=30% 家数, "mid_count": 20-30% 家数,
          "top": 按 pledge_ratio 降序前 30 条（每条额外加 risk 字段）}。
    """
    rows = rows or []
    high_count = 0
    mid_count = 0
    ranked = []  # [(ratio_float, item)]，仅收集比例有效的行
    for r in rows:
        if not isinstance(r, dict):
            continue
        ratio = r.get("pledge_ratio")
        try:
            ratio = float(ratio) if ratio is not None else None
        except (TypeError, ValueError):
            ratio = None
        if ratio is None:
            continue
        item = dict(r)
        item["risk"] = pledge_risk(ratio)
        ranked.append((ratio, item))
        if ratio >= 30:
            high_count += 1
        elif ratio >= 20:
            mid_count += 1
    ranked.sort(key=lambda x: x[0], reverse=True)
    return {
        "total": len(rows),
        "high_count": high_count,
        "mid_count": mid_count,
        "top": [item for _, item in ranked[:30]],
    }


# ---------------- DB 函数 ----------------

def _ratio_dict(r: PledgeRatio) -> dict:
    return {
        "symbol": r.symbol,
        "name": r.name,
        "trade_date": r.trade_date,
        "industry": r.industry,
        "pledge_ratio": r.pledge_ratio,
        "pledge_shares": r.pledge_shares,
        "pledge_mv": r.pledge_mv,
        "pledge_count": r.pledge_count,
        "pledge_shares_unlimit": r.pledge_shares_unlimit,
        "pledge_shares_limit": r.pledge_shares_limit,
        "pct_1y": r.pct_1y,
    }


def _detail_dict(r: PledgeDetail) -> dict:
    return {
        "symbol": r.symbol,
        "name": r.name,
        "holder": r.holder,
        "pledge_shares": r.pledge_shares,
        "holder_ratio": r.holder_ratio,
        "total_ratio": r.total_ratio,
        "institution": r.institution,
        "latest_price": r.latest_price,
        "pledge_close": r.pledge_close,
        "est_close_line": r.est_close_line,
        "start_date": r.start_date,
        "end_date": r.end_date,
        "status": r.status,
    }


def _profile_dict(r: PledgeProfile) -> dict:
    return {
        "trade_date": r.trade_date,
        "total_ratio": r.total_ratio,
        "company_count": r.company_count,
        "deal_count": r.deal_count,
        "total_shares": r.total_shares,
        "total_mv": r.total_mv,
        "idx300": r.idx300,
        "idx_pct": r.idx_pct,
    }


def get_pledge_warnings() -> dict:
    """全市场质押风险聚合：查全表后交给纯函数 pledge_warnings。"""
    with SessionLocal() as db:
        rows = db.query(PledgeRatio).all()
    return pledge_warnings([_ratio_dict(r) for r in rows])


def get_stock_pledge(symbol: str) -> dict:
    """单只股票质押全景：最新比例 + 股东明细（结束日降序）+ 市场概况（最近10条升序）。"""
    with SessionLocal() as db:
        ratio_row = (
            db.query(PledgeRatio)
            .filter(PledgeRatio.symbol == symbol)
            .order_by(PledgeRatio.trade_date.desc())
            .first()
        )
        detail_rows = (
            db.query(PledgeDetail)
            .filter(PledgeDetail.symbol == symbol)
            .order_by(PledgeDetail.end_date.desc())
            .all()
        )
        profile_rows = (
            db.query(PledgeProfile)
            .order_by(PledgeProfile.trade_date.desc())
            .limit(10)
            .all()
        )
    return {
        "ratio": _ratio_dict(ratio_row) if ratio_row else None,
        "details": [_detail_dict(r) for r in detail_rows],
        "profile": [_profile_dict(r) for r in reversed(profile_rows)],
    }


def get_pledge_profile() -> dict:
    """市场整体质押概况：最近 60 条升序序列 + 最新一条。"""
    with SessionLocal() as db:
        rows = (
            db.query(PledgeProfile)
            .order_by(PledgeProfile.trade_date.desc())
            .limit(60)
            .all()
        )
    series = [_profile_dict(r) for r in reversed(rows)]
    return {
        "series": series,
        "latest": series[-1] if series else None,
    }
