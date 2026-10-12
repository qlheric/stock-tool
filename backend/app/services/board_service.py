"""个股板块映射服务：新浪行业 + 巨潮行业补齐，建立 symbol→板块 映射表。"""
from sqlalchemy import select

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.board import StockBoard
from app.models.stock import StockBasic

logger = get_logger("board_service", "data")


@retry(max_tries=3)
def _fetch_sina_boards() -> list[dict]:
    """新浪行业板块列表 + 各行业成分股。"""
    import akshare as ak

    spot = ak.stock_sector_spot(indicator="新浪行业")
    boards = []
    for _, row in spot.iterrows():
        board_name = str(row.get("板块", "")).strip()
        sector_label = str(row.get("label", "")).strip()
        if not board_name or not sector_label:
            continue
        try:
            detail = ak.stock_sector_detail(sector=sector_label)
            for _, d in detail.iterrows():
                code = str(d.get("code", "")).strip().zfill(6)
                boards.append(
                    {
                        "symbol": code,
                        "name": str(d.get("name", "")).strip(),
                        "board": board_name,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("新浪板块 %s 成分股失败: %s", board_name, exc)
    return boards


@retry(max_tries=2)
def _cninfo_board(symbol: str) -> str | None:
    """巨潮个股资料查询所属行业（制造业细分）。"""
    import akshare as ak

    try:
        p = ak.stock_profile_cninfo(symbol=symbol)
        if p is None or p.empty:
            return None
        return str(p.iloc[0].get("所属行业", "")).strip() or None
    except Exception:  # noqa: BLE001
        return None


def _infer_market(symbol: str) -> str:
    """按代码前缀推断交易所后缀，供东财 SECUCODE 使用。

    StockBasic.market 对新上市/北交所股常为空，若直接默认 SZ 会把沪/北交所代码拼错
    导致 F10 查空。前缀规则：6 开头→SH；0/3 开头→SZ；其余(4/8/9, 含 920 北交所)→BJ。
    """
    if symbol.startswith("6"):
        return "SH"
    if symbol.startswith(("0", "3")):
        return "SZ"
    return "BJ"


def _em_f10_industry(symbol: str, market: str = "", session=None) -> str | None:
    """东财 datacenter F10 基本资料取证监会行业（INDUSTRYCSRC1）。

    datacenter-web.eastmoney.com RPT_F10_BASIC_ORGINFO —— 本环境实测可用（push2 域被风控，
    报表域正常，486072 条通用报表可返回）。SECUCODE 后缀：SH/SZ/BJ。market 为空时按代码
    前缀推断（_infer_market），避免新股/北交所股被默认成 SZ 而查空。
    """
    import json

    if session is None:
        import requests

        session = requests.Session()
        session.headers.update(
            {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
        )
    suffix = (market or _infer_market(symbol)).upper()
    # 2026-10-12 DSH 补（补完交付件 `2026-09-13-source-backfill-script-ready-claude.md` 的第 1b 处）：
    #   这道闸防的是**静默查空**复发 —— `StockBasic.market` 现已改为**板块语义**（主板/创业板/科创板/北交所），
    #   调用方若把 `stock.market` 直接传进来，会拼出 `600519.主板` 这类非法 SECUCODE ⇒ F10 查空、
    #   而**上层拿到空串当成"没有行业"** ⇒ 静默失效。**失败要看得见**，故在此显式断言。
    # 亲验依据（加闸前已核）：`_infer_market` 有兜底 `return "BJ"` ⇒ 只会返 SH/SZ/BJ；
    #   本函数**唯一调用点** `board_service.py:138` 传的是 `_infer_market(stock.symbol)` ⇒ 合法，
    #   故本断言**不会**误伤现有链路，只在未来误传时才红。
    assert suffix in ("SH", "SZ", "BJ"), f"SECUCODE 后缀非法：{suffix!r}（market 列是行业语义，勿传入）"
    secu_code = f"{symbol}.{suffix}"
    url = (
        "https://datacenter-web.eastmoney.com/api/data/v1/get?"
        "reportName=RPT_F10_BASIC_ORGINFO&columns=ALL"
        f"&filter=(SECUCODE%3D%22{secu_code}%22)&pageNumber=1&pageSize=1"
    )
    resp = session.get(url, timeout=10)
    data = json.loads(resp.text)
    rows = (data.get("result") or {}).get("data") or []
    if rows and rows[0].get("INDUSTRYCSRC1"):
        return str(rows[0]["INDUSTRYCSRC1"]).strip()
    return None


def backfill_board_em() -> dict:
    """用东财 datacenter F10 补齐 StockBoard 缺口（新浪未覆盖的股票）。

    策略：datacenter 报表域（本环境实测可用，未被风控）+ 0.3s 间隔。
    只处理活跃股中无分类的（缺口通常 <200 只，约 1 分钟）。
    返回 {"filled": n, "failed": [...]}。
    """
    import time

    import requests

    from app.models.stock import StockBasic

    session = requests.Session()
    session.headers.update(
        {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
    )

    db = SessionLocal()
    try:
        missing = (
            db.query(StockBasic)
            .filter(
                StockBasic.is_active == 1,
                ~StockBasic.symbol.in_(db.query(StockBoard.symbol)),
            )
            .order_by(StockBasic.symbol)
            .all()
        )
        total = len(missing)
        logger.info("东财补齐：待分类 %d 只", total)
        filled = 0
        failed = []
        for i, stock in enumerate(missing):
            board = None
            for attempt in range(3):
                try:
                    # 后缀恒由代码前缀推断：StockBasic.market 现已改为「主板/创业板/科创板/北交所」
                    # （板块语义），不再兼容 SECUCODE 后缀，直接透传会让 '600519.主板' 查空。
                    board = _em_f10_industry(stock.symbol, _infer_market(stock.symbol), session)
                    if board:
                        break
                except Exception as exc:  # noqa: BLE001
                    if attempt == 2:
                        logger.warning("东财补齐 %s 失败: %s", stock.symbol, exc)
                    time.sleep(0.4)
            if board:
                db.add(StockBoard(symbol=stock.symbol, name=stock.name, board=board))
                filled += 1
            else:
                failed.append(stock.symbol)
            if i % 30 == 0:
                db.flush()
            time.sleep(0.8)  # 间隔防报表域频率风控
        db.commit()
        logger.info("东财补齐完成：%d/%d，失败 %d", filled, total, len(failed))
        return {"total": total, "filled": filled, "failed": failed}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("东财补齐失败: %s", exc)
        return {"total": 0, "filled": 0, "failed": []}
    finally:
        db.close()


def update_board_map() -> int:
    """重建板块映射：新浪全量 + 巨潮补齐未覆盖股票。"""
    # 1. 新浪行业成分股
    sina = _fetch_sina_boards()
    # 2. 已覆盖代码集合
    covered = {b["symbol"] for b in sina}

    # 3. 未覆盖股票（用巨潮单股查询补齐）
    db = SessionLocal()
    try:
        all_stocks = db.execute(select(StockBasic.symbol).order_by(StockBasic.id)).scalars().all()
    finally:
        db.close()
    missing = [s for s in all_stocks if s not in covered]

    cninfo_records = []
    for i, sym in enumerate(missing):
        if i % 200 == 0:
            logger.info("巨潮补齐进度：%d/%d", i, len(missing))
        board = _cninfo_board(sym)
        if board:
            cninfo_records.append({"symbol": sym, "name": "", "board": board})
    logger.info("巨潮补齐 %d 只", len(cninfo_records))

    # 4. 入库（清空重建）
    all_records = sina + cninfo_records
    db = SessionLocal()
    try:
        db.query(StockBoard).delete()
        seen: set[str] = set()
        inserted = 0
        for b in all_records:
            if b["symbol"] in seen:
                continue
            seen.add(b["symbol"])
            db.add(StockBoard(**b))
            inserted += 1
        db.commit()
        logger.info("板块映射重建完成：%d 只（新浪 %d + 巨潮 %d）", inserted, len(sina), len(cninfo_records))
        return inserted
    except Exception as exc:  # noqa: BLE001
        logger.warning("板块映射入库失败: %s", exc)
        return 0
    finally:
        db.close()


def get_board(symbol: str) -> str:
    """查询个股所属板块。"""
    db = SessionLocal()
    try:
        row = db.execute(select(StockBoard).where(StockBoard.symbol == symbol)).scalar_one_or_none()
        return row.board if row else ""
    finally:
        db.close()
