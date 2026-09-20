"""增强数据入库逻辑（新闻/财务/估值，幂等 upsert）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily

logger = get_logger("ingest_enhance", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def upsert_news(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, StockNews, ts_code=rec["ts_code"], title=rec["title"], publish_time=rec["publish_time"]):
            continue
        db.add(StockNews(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_financial(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, FinancialMetric, ts_code=rec["ts_code"], report_date=rec["report_date"]):
            continue
        db.add(FinancialMetric(**rec))
        inserted += 1
    db.commit()
    return inserted


# 口径断点（2026-09-16 派单 20260916-1155 ② 确认）：此日及之后 = Tushare，之前 = 百度历史。
# 实测依据：8-14 及以前逐日 5,543 只齐全；8-15 起断崖到 100 只（百度链路「钉死前 N 只」缺陷）。
VALUATION_CUTOVER_DATE = "2026-08-15"


def caliber_of(trade_date: str) -> str:
    """按断点判定某交易日「应属」的口径（纯函数）。"""
    return "tushare" if str(trade_date) >= VALUATION_CUTOVER_DATE else "baidu"


def _assert_caliber(source: str | None, trade_date: str) -> None:
    """**L2 区间硬闸**（防手滑）：显式口径与断点判定的口径不一致即拒绝。

    只拦「显式声明且越界」的调用；source=None 视为未声明，由本函数按断点补全。
    """
    want = caliber_of(trade_date)
    if source is not None and source != want:
        raise ValueError(
            f"估值口径越界：trade_date={trade_date} 应写 {want}，收到 {source}"
            f"（断点 {VALUATION_CUTOVER_DATE}）"
        )


def upsert_valuation(db: Session, records: list[dict], source: str | None = None) -> dict:
    """写估值长表（幂等 upsert + L1/L2 双闸 + L3 溯源）。

    - **L2 区间硬闸**：整批先验口径，任一行越界即整批拒绝（防「半批写入」）。
    - **L1 写入口互斥**：同一 `(ts_code, indicator, trade_date)` 只允许存在一个口径。
      已存在同 key 行时：`source` 非空且不同 ⇒ 抛错（真冲突）；
      `source` 为空（断点前的历史遗留）或相同 ⇒ 就地覆盖 value + source。
      这样断点确立前由旧链路写下的 `trade_date >= 断点` 行会被新口径**覆盖归一**，
      不会出现「同一日期两口径各写一部分」。
    - **回填戒律**（AGENTS v1.8.4①）：`value` 为空的行直接跳过，绝不用 None 覆盖已有值。

    返回 `{"inserted": n, "updated": n, "skipped": n}`。
    """
    if not records:
        return {"inserted": 0, "updated": 0, "skipped": 0}

    # L2：整批按日期验口径（records 若跨口径日期，逐行判定）
    for rec in records:
        _assert_caliber(source, rec["trade_date"])

    # 回填戒律：空值不写（避免 None 覆盖）
    records = [r for r in records if r.get("value") is not None]
    if not records:
        return {"inserted": 0, "updated": 0, "skipped": 0}

    dates = sorted({r["trade_date"] for r in records})
    # 一次性取回本批日期下的既有行，避免逐条 _exists 的 N 次查询
    # （全市场单日 = 5,000 只 × 3 指标 ≈ 15,000 行/次，逐条查会慢数千倍）
    existing = {
        (r.ts_code, r.indicator, r.trade_date): r
        for r in db.query(ValuationDaily).filter(ValuationDaily.trade_date.in_(dates)).all()
    }

    inserted = updated = skipped = 0
    for rec in records:
        key = (rec["ts_code"], rec["indicator"], rec["trade_date"])
        src = source or caliber_of(rec["trade_date"])  # L3：未声明则按断点补全
        cur = existing.get(key)
        if cur is None:
            db.add(ValuationDaily(source=src, **rec))
            inserted += 1
            continue
        if cur.source and cur.source != src:  # L1：异口径真冲突
            raise ValueError(
                f"估值口径冲突：{key} 库内已为 {cur.source}，本次要写 {src}（严禁同日两口径并存）"
            )
        cur.value = rec["value"]
        cur.source = src
        updated += 1

    db.commit()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}
