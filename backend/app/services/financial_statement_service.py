# -*- coding: utf-8 -*-
"""财务报表服务（Beta 4.0 新工程第二步）：balancesheet / cashflow 拉取+清洗+落库。

口径（铁律）：
- 主源 Tushare `balancesheet(ts_code=)` / `cashflow(ts_code=)`，**逐股**（实测不支持 period
  全市场批量，需 ts_code，与 fina_indicator 同）。
- point-in-time：ann_date = 公告日，end_date = 报告期，两者都存；回放只用 ann_date。
- 只存业绩验证因子需要的关键字段（合同负债/预付款/预收款/总资产 + CapEx/OCF/净利/自由现金流），
  单位 = 元（Tushare 原值）。

纯函数（_norm_float/_norm_date/build_*_rows）不碰网络与数据库，便于单测（防烧配额）。
"""
import numpy as np
from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.financial_statement import FinancialBalanceSheet, FinancialCashFlow
from app.models.kline import KlineDaily
from app.models.stock import StockBasic

logger = get_logger("financial_statement", "calc")

BS_FLOAT_FIELDS = ("contract_liab", "prepayment", "adv_receipts", "total_assets")
CF_FLOAT_FIELDS = ("c_pay_acq_const_fiolta", "n_cashflow_act", "net_profit", "free_cashflow")


def _norm_float(v) -> float | None:
    """numpy/pandas NaN/Inf → None。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return f


def _norm_date(v) -> str:
    """YYYYMMDD / YYYY-MM-DD → YYYY-MM-DD。"""
    s = str(v or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else ""


def _build_rows(records: list[dict], float_fields: tuple) -> list[dict]:
    """通用：财报原始记录 → 规范化落库行（dict）。纯函数。

    只保留**合并报表**（report_type=1；母公司报表 report_type=2 不反映集团整体），
    同一 (ts_code, end_date) 取**最新 ann_date** 去重（预告→正式报→更正）。
    """
    latest: dict[tuple[str, str], dict] = {}
    for r in records or []:
        if str(r.get("report_type") or "1") != "1":
            continue
        ts_code = (r.get("ts_code") or "").strip()
        ed = _norm_date(r.get("end_date"))
        ann = _norm_date(r.get("ann_date"))
        if not ts_code or not ed or not ann:
            continue
        key = (ts_code, ed)
        cur = latest.get(key)
        if cur is not None and (cur["ann_date"] or "") >= ann:
            continue
        row = {"ts_code": ts_code, "end_date": ed, "ann_date": ann}
        for f in float_fields:
            row[f] = _norm_float(r.get(f))
        latest[key] = row
    return list(latest.values())


def build_bs_rows(records: list[dict]) -> list[dict]:
    """balancesheet 原始记录 → 落库行。纯函数。"""
    return _build_rows(records, BS_FLOAT_FIELDS)


def build_cf_rows(records: list[dict]) -> list[dict]:
    """cashflow 原始记录 → 落库行。纯函数。"""
    return _build_rows(records, CF_FLOAT_FIELDS)


def _upsert(db, model, rows: list[dict]) -> int:
    """幂等落库：按 (ts_code, end_date, ann_date) 查重，存在则更新，不存在则插入。"""
    n = 0
    for r in rows:
        existing = (
            db.query(model)
            .filter(
                model.ts_code == r["ts_code"],
                model.end_date == r["end_date"],
                model.ann_date == r["ann_date"],
            )
            .first()
        )
        if existing is None:
            db.add(model(**r))
        else:
            for k, v in r.items():
                if k not in ("ts_code", "end_date", "ann_date"):
                    setattr(existing, k, v)
        n += 1
    db.commit()
    return n


def upsert_bs(db, rows: list[dict]) -> int:
    return _upsert(db, FinancialBalanceSheet, rows)


def upsert_cf(db, rows: list[dict]) -> int:
    return _upsert(db, FinancialCashFlow, rows)


def _sample_pool(db, limit: int | None) -> list[str]:
    """样本池：limit=None 取全 A 活跃非 ST 非北交所；否则最近交易日成交额前 N（排除 .BJ）。"""
    if limit is None:
        rows = (
            db.query(StockBasic.ts_code)
            .filter(
                StockBasic.is_active == 1,
                ~StockBasic.name.like("%ST%"),
                ~StockBasic.ts_code.like("%.BJ"),
            )
            .all()
        )
        return [r[0] for r in rows]
    latest = db.query(func.max(KlineDaily.trade_date)).scalar()
    rows = (
        db.query(KlineDaily.ts_code)
        .filter(KlineDaily.trade_date == latest, ~KlineDaily.ts_code.like("%.BJ"))
        .order_by(KlineDaily.amount.desc())
        .limit(limit)
        .all()
    )
    return [r[0] for r in rows]


def fetch_financial_statements(limit: int | None = None, start: str = "20230101", end: str = "") -> dict:
    """逐股拉取 balancesheet + cashflow 并落库（全 A 扩池，一次两接口）。

    limit=None 全 A（约 5000 股 × 2 接口，0.5s 节流 ≈ 40 分钟）；limit=N 成交额前 N（快速抽样）。
    """
    from app.collectors.tushare_adapter import get_adapter

    adapter = get_adapter()
    if adapter is None:
        logger.warning("Tushare 未配置 token，跳过财务报表拉取")
        return {"skipped": True, "reason": "no_token"}

    db = SessionLocal()
    ok = fail = bs_rows = cf_rows = 0
    try:
        pool = _sample_pool(db, limit)
        mode = "全 A 扩池" if limit is None else "成交额前 %d" % limit
        logger.info("财务报表拉取：样本池 %d 只（%s）", len(pool), mode)
        for i, ts_code in enumerate(pool):
            try:
                bs = adapter.balancesheet(ts_code, start, end)
                cf = adapter.cashflow(ts_code, start, end)
                bs_rows += upsert_bs(db, build_bs_rows(bs))
                cf_rows += upsert_cf(db, build_cf_rows(cf))
                ok += 1
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("财务报表拉取失败 %s: %s", ts_code, exc)
            if (i + 1) % 500 == 0:
                logger.info("财务报表拉取进度：%d/%d，成功 %d 失败 %d，落库 %d+%d 行",
                            i + 1, len(pool), ok, fail, bs_rows, cf_rows)
        logger.info("财务报表拉取完成：成功 %d 失败 %d，资产负债表 %d 行，现金流量表 %d 行",
                    ok, fail, bs_rows, cf_rows)
    finally:
        db.close()
    return {"ok": ok, "fail": fail, "balance_sheet_rows": bs_rows, "cash_flow_rows": cf_rows}
