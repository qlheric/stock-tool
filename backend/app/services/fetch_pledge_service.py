"""P2 排雷：股权质押数据采集编排（采集 + 幂等入库，逐接口独立容错）。"""
from sqlalchemy import func

from app.collectors.pledge_adapter import PledgeAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.pledge import PledgeRatio
from app.services.ingest_pledge import (
    upsert_pledge_details,
    upsert_pledge_profile,
    upsert_pledge_ratios,
)
from app.services.pledge_service import STALE_ALERT_DAYS, staleness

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

    返回 {"ratios": 新增行数, "details": 新增行数, "profile": 新增行数，
          "as_of"/"stale_days"/"stale"/"advanced"/"success"}。

    A5（2026-10-03）：前三个计数只说明"写了几行"，**不说明数据是不是新的** ——
    上游比例快照实测停在 2024-09-06，而接口照样返回 2294 行、幂等入库后 inserted=0，
    日志只剩 INFO「ratios: 0」，与"今天确实没有新数据"完全同形。
    故本函数额外断言**上游 trade_date 是否前进**，并把
    `success = advanced and not stale` 写进返回值（**0 新行不得视为成功**）。
    其余四个字段一律针对 `pledge_ratio` 这一路（停滞的那一路）；`details`/`profile`
    的日期语义不同（明细是合同日期、概况是周频序列），不套用该判据。
    """
    adapter = PledgeAdapter()
    result = {"ratios": 0, "details": 0, "profile": 0}

    try:
        records = adapter.get_pledge_ratios()
        # 上游最新快照日期（空表 -> ""），必须在入库前取：入库只增不改，取入库后的库值无意义
        as_of = max((r.get("trade_date") or "" for r in records), default="")
        with SessionLocal() as db:
            prev_max = db.query(func.max(PledgeRatio.trade_date)).scalar() or ""
            result["ratios"] = upsert_pledge_ratios(db, records)
        # 前进判据：上游日期必须晚于库里已有的最大日期（同日重跑 => False，属正常，见下）
        advanced = bool(as_of) and as_of > prev_max
        result.update(advanced=advanced, **staleness(as_of))
        # A5：《0 新行不得视为成功》—— 未前进 或 停滞超阈值 都算异常。
        # 同日重跑也会命中"未前进"，但推送按「同日+标题」去重 ⇒ 一天最多一条，不会刷屏。
        result["success"] = bool(advanced and not result["stale"])
        if not advanced or result["stale"]:
            if not as_of:
                why = "上游返回 0 行 / 无有效 trade_date（取数失败，不得与 确实没有 混为一谈）"
            elif not advanced:
                why = f"上游 trade_date 未前进（库内 {prev_max or '空'}）"
            else:
                why = f"上游 trade_date 停滞 {result['stale_days']} 天（阈值 {STALE_ALERT_DAYS} 天）"
            logger.error(
                "质押比例数据不新鲜：%s；as_of=%s stale_days=%s 新增 %d 行"
                " => 本轮不得视为成功（接口照常对外输出该快照的风险等级）",
                why, as_of or "(空)", result["stale_days"], result["ratios"],
            )
            # 2026-12-10（b25）**停推**：本告警盯的是 `pledge_ratio`，其上游
            # `stock_gpzy_pledge_ratio_em` 自 2024-09-06 起就没再更新（stale_days>800），
            # 而业务真正消费的是 `pledge_profile`（最新 2026-12-04，活数据）
            # ⇒ 本告警的对象已废弃，保留上面的 ERROR 日志、不再每日推送。
            # 若要恢复：把下面 push 段取消注释。
            # from app.services.push_service import push_message
            # push_message(
            #     "股权质押数据停滞",
            #     f"质押比例上游快照：{why}。as_of={as_of or '(空)'}"
            #     f" stale_days={result['stale_days']} 本轮新增 {result['ratios']} 行。",
            # )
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
