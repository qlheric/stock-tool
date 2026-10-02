"""P2 排雷：股权质押风险服务。

纯函数 pledge_risk / pledge_warnings / staleness 不依赖数据库，可直接单测；
DB 函数统一走 app.core.database.SessionLocal（测试时可 monkeypatch）。
"""
import datetime as dt

from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.pledge import PledgeDetail, PledgeProfile, PledgeRatio

logger = get_logger("pledge_service", "data")

# A5（2026-10-03 派单）：上游数据日期超过该天数未前进 ⇒ 视为停滞。
# 实测：质押比例接口的 trade_date 停在 2024-09-06（全表仅此一个日期，2294 行），
# 而接口本身照常返回 2294 行 ⇒ 「0 新行」被当成「成功」，现价风险照常对外输出。
# 30 天的上限口径参考质押概况（周频序列，实测最新 2026-09-24，9 天）——周频数据的正常间隔
# 远小于阈值，不会误报；而日频的比例快照停滞 757 天必报。
STALE_ALERT_DAYS = 30


def staleness(as_of: str | None, today: dt.date | None = None) -> dict:
    """上游数据日期 -> {"as_of", "stale_days", "stale"}（纯函数，可单测）。

    `as_of` 为空（上游返空 / 未取到 / 形状不合规）⇒ `stale=True` 且 `stale_days=None`：
    **「没拿到数据」与「数据是新鲜的」必须可分辨** —— 取不到数不得算新鲜。
    """
    today = today or dt.date.today()
    if not as_of:
        return {"as_of": "", "stale_days": None, "stale": True}
    try:
        d = dt.date.fromisoformat(str(as_of)[:10])
    except ValueError:  # 形状不合规（如 A4 修掉的 'NaT' 字面量）⇒ 同样按停滞处理
        return {"as_of": str(as_of), "stale_days": None, "stale": True}
    days = (today - d).days
    return {"as_of": d.isoformat(), "stale_days": days, "stale": days > STALE_ALERT_DAYS}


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
    """全市场质押风险聚合：查全表后交给纯函数 pledge_warnings。

    A5：返回体带 `as_of` / `stale_days` / `stale`（数据日期取自库内 `pledge_ratio` 的
    最大 trade_date）—— 上游比例快照停滞时，接口仍会吐出「当前」风险等级，
    没有这三个字段调用方就分不出「今天的数」和「两年前的数」。
    """
    with SessionLocal() as db:
        rows = db.query(PledgeRatio).all()
        as_of = db.query(func.max(PledgeRatio.trade_date)).scalar()
    out = pledge_warnings([_ratio_dict(r) for r in rows])
    out.update(staleness(as_of))  # {"as_of", "stale_days", "stale"}
    return out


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
