"""P2 排雷：股权质押数据采集编排（采集 + 幂等入库，逐接口独立容错）。"""
from app.collectors.pledge_adapter import PledgeAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.ingest_pledge import (
    upsert_pledge_details,
    upsert_pledge_profile,
    upsert_pledge_ratios,
)

logger = get_logger("fetch_pledge_service", "data")


def _dedupe_details(records: list[dict]) -> list[dict]:
    """按全字段值去重（akshare 分页返回完全重复的行）。"""
    seen = set()
    out = []
    for r in records:
        key = tuple(r.get(k) for k in (
            "symbol", "name", "holder", "pledge_shares", "holder_ratio", "total_ratio",
            "institution", "latest_price", "pledge_close", "est_close_line",
            "start_date", "end_date", "status",
        ))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def update_pledge_data() -> dict:
    """采集三接口并 upsert，各自 try/except 容错，失败记 error 不影响其它接口。

    返回 {"ratios": 新增行数, "details": 新增行数, "profile": 新增行数}。
    """
    adapter = PledgeAdapter()
    result = {"ratios": 0, "details": 0, "profile": 0}

    try:
        records = adapter.get_pledge_ratios()
        with SessionLocal() as db:
            result["ratios"] = upsert_pledge_ratios(db, records)
    except Exception as exc:  # noqa: BLE001
        logger.error("质押比例采集/入库失败: %s", exc)

    try:
        records = _dedupe_details(adapter.get_pledge_details())
        with SessionLocal() as db:
            result["details"] = upsert_pledge_details(db, records)
    except Exception as exc:  # noqa: BLE001
        logger.error("质押明细采集/入库失败: %s", exc)

    try:
        records = adapter.get_pledge_profile()
        with SessionLocal() as db:
            result["profile"] = upsert_pledge_profile(db, records)
    except Exception as exc:  # noqa: BLE001
        logger.error("质押概况采集/入库失败: %s", exc)

    return result
