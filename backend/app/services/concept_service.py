"""东财概念板块成分股服务：采集 → 入库（幂等 upsert）→ 定时入口。

2026-08-26 新增。补充两级进化架构"板块内单独进化"最缺的
「概念板块 → 成分股映射」+ 概念板块当日表现。

数据链：fetch_concept_boards()（概念板块列表）→ fetch_concept_members(bk)（各板块成分股）
→ 入库 concept_board（板块快照）+ concept_member（板块→成分股）。
幂等：按 (concept_code, trade_date)/(concept_code, symbol, trade_date) upsert。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.concept import ConceptBoard, ConceptMember
from app.services.concept_adapter import fetch_concept_boards, fetch_concept_members

logger = get_logger("concept_service", "data")


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _exists(db, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def _dedupe_boards(boards: list[dict]) -> list[dict]:
    """按 concept_code 去重（东财 clist 分页偶发重复板块码，如 BK0706 出现两次，
    而 SessionLocal autoflush=False → 重复 add 同一 (concept_code, trade_date) 会 UNIQUE 冲突）。"""
    seen: set[str] = set()
    out = []
    for b in boards:
        code = b.get("concept_code")
        if code and code not in seen:
            seen.add(code)
            out.append(b)
    return out


def update_concept_boards() -> dict:
    """采集东财概念板块列表并入库。返回 {boards}。

    修复（2026-08-28）：同日二次刷新时走"更新"分支——此前把 _exists(布尔) 当 ORM 行用，
    当天已有板块行(如手动刷新/早间采集)时 exist=True → True.concept_name 报 AttributeError。
    改为直接查询 ORM 行。
    """
    boards = _dedupe_boards(fetch_concept_boards())
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        inserted = updated = 0
        for b in boards:
            if not b.get("concept_code"):
                continue
            exist = (
                db.query(ConceptBoard)
                .filter(
                    ConceptBoard.concept_code == b["concept_code"],
                    ConceptBoard.trade_date == today,
                )
                .first()
            )
            data = {
                "concept_code": b["concept_code"],
                "concept_name": b.get("concept_name", ""),
                "trade_date": today,
                "pct_chg": b.get("pct_chg"),
                "lead_stock": b.get("lead_stock", ""),
                "up_count": None,  # 待成分股聚合
                "down_count": None,
                "total_mv": b.get("total_mv"),
                "main_inflow": None,
                "source": b.get("source", "em"),   # 2026-09-22：源链命中哪家就记哪家
                "created_at": _now(),
            }
            if exist:
                exist.concept_name = data["concept_name"]
                exist.pct_chg = data["pct_chg"]
                exist.lead_stock = data["lead_stock"]
                exist.total_mv = data["total_mv"]
                updated += 1
            else:
                db.add(ConceptBoard(**data))
                inserted += 1
        db.commit()
        logger.info("概念板块入库: 新增 %d, 更新 %d", inserted, updated)
        return {"boards": len(boards), "inserted": inserted, "updated": updated}
    finally:
        db.close()


def update_concept_members(max_boards: int = 20, trade_date: str = "") -> dict:
    """增量采集**未覆盖**概念板块的成分股并入库（分批推进，防封）。

    max_boards: 本批采集的板块数上限（默认 20，分批慢慢补全 504 个）。
    trade_date: 采集归属日，默认今天。
    增量逻辑：查询该日已采集成分股的 concept_code 集合，从全部概念板块中排除已采的，
    取"未覆盖"的前 max_boards 个采集 —— 多次调用可逐步覆盖所有板块，且不重复请求已采板块。
    返回 {boards, members, covered, total, remaining}。
    """
    import time

    from sqlalchemy import func, select

    from app.models.concept import ConceptMember

    today = trade_date or dt.date.today().isoformat()
    boards = _dedupe_boards(fetch_concept_boards())  # 全量概念板块（涨幅降序，已去重）
    db = SessionLocal()
    try:
        # 当日已采集成分股的板块集合
        covered_codes = set(
            db.execute(
                select(ConceptMember.concept_code)
                .where(ConceptMember.trade_date == today)
                .distinct()
            ).scalars().all()
        )
        # 待采集 = 全部 - 已采
        pending = [b for b in boards if b.get("concept_code") not in covered_codes]
        # 本批采集：未覆盖的前 max_boards 个
        batch = pending[:max_boards]
        total_members = 0
        for b in batch:
            bk = b.get("concept_code")
            if not bk:
                continue
            # 2026-09-22 修：板块源链可能给出非东财码（同花顺源用 T+hash）⇒
            # 成分股接口只认东财 BK 码，非 BK 一律跳过（否则每批 20 次注定失败的请求）。
            if not str(bk).startswith("BK"):
                continue
            members = fetch_concept_members(bk)
            inserted = 0
            for m in members:
                symbol = m.get("symbol")
                if not symbol or not symbol.isdigit():
                    continue
                if _exists(db, ConceptMember, concept_code=bk, symbol=symbol, trade_date=today):
                    continue
                db.add(ConceptMember(
                    concept_code=bk,
                    concept_name=b.get("concept_name", ""),
                    symbol=symbol,
                    name=m.get("name", ""),
                    trade_date=today,
                    pct_chg=m.get("pct_chg"),
                    source="em",
                ))
                inserted += 1
                total_members += 1
            db.commit()
            # 板块间节流（防封）：每采一块 sleep 一点
            time.sleep(0.8)
            logger.info("概念板块 %s(%s) 成分股入库 %d", b.get("concept_name"), bk, inserted)
        logger.info("概念成分股增量入库: 本批 %d 板块/%d 成员, 已覆盖 %d/%d, 剩余 %d",
                    len(batch), total_members, len(boards) - len(pending), len(boards), len(pending))
        return {
            "boards": len(batch), "members": total_members,
            "covered": len(boards) - len(pending), "total": len(boards),
            "remaining": len(pending),
        }
    finally:
        db.close()


def run_concept_refresh() -> dict:
    """定时入口：采集概念板块列表 + 一批未覆盖板块成分股（增量分批，防封）。"""
    board_res = update_concept_boards()
    member_res = update_concept_members(max_boards=20)
    return {"boards": board_res, "members": member_res}
