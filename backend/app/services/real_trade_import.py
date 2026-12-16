# -*- coding: utf-8 -*-
"""实盘成交导入通道（A7 · E4 前置 · 2026-12-16）。

现状：`real_position_service` 只有逐笔手动 `buy()` / `sell()` API（router `/real-position/buy|sell`），
没有「券商导出流水批导入」的通道（A7 未开发）。本模块补最小可用版：

- 输入：CSV 文本（列名支持中文券商常见表头：成交日期/证券代码/买卖方向/成交价/成交数量/备注），
  或已归一化的 rows（list[dict]）。
- 归一：action（买入/卖出/buy/sell…）→ buy/sell；日期多种格式 → YYYY-MM-DD；代码 → resolve_ts_code。
- 幂等：对已有 `real_trade` 行做键 `(ts_code, trade_date, action, price, qty)` 去重 ⇒ 重复导入不重复记账。
- 顺序：按 trade_date 排序后逐笔调用现有的 `buy()` / `sell()`（加权成本、部分卖出、盈亏口径仍走老服务）。
- dry_run：只解析+去重预检，不写库。

局限（诚实标注）：按现有 buy/sell 的调用方不传手续费；同一笔同价同量同日多笔会被幂等键当重复（券商合并单场景正常；
真有同日同价同量两笔需拆两行或手工补录）。不连券商接口、不碰网络。
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from typing import Any

_ACTION_BUY = {"buy", "b", "买", "买入", "证券买入", "融资买入"}
_ACTION_SELL = {"sell", "s", "卖", "卖出", "证券卖出", "融券卖出"}
_COLS: dict[str, tuple[str, ...]] = {
    "trade_date": ("trade_date", "成交日期", "交易日期", "日期", "date", "成交时间"),
    "code": ("ts_code", "code", "证券代码", "股票代码", "代码"),
    "action": ("action", "side", "买卖方向", "买卖标志", "方向", "操作"),
    "price": ("price", "成交价", "成交价格", "成交均价", "均价"),
    "qty": ("qty", "成交数量", "成交量", "数量", "股数"),
    "reason": ("reason", "备注", "note"),
}


def _pick(row: dict, field: str) -> Any:
    for k in _COLS[field]:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def normalize_date(v: Any) -> str:
    """日期归一：20261216 / 2026-12-16 / 2026/12/16 / 带时分秒 → YYYY-MM-DD。"""
    s = str(v).strip()
    m = re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})", s)
    if not m:
        raise ValueError(f"无法识别日期: {v!r}")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    dt.date(y, mo, d)  # 校验合法
    return f"{y:04d}-{mo:02d}-{d:02d}"


def normalize_action(v: Any) -> str:
    s = str(v or "").strip().lower()
    if s in _ACTION_BUY:
        return "buy"
    if s in _ACTION_SELL:
        return "sell"
    raise ValueError(f"无法识别买卖方向: {v!r}")


def normalize_row(row: dict) -> dict:
    """把一行（中文/英文表头皆可）归一为 {trade_date, code, action, price, qty, reason}。"""
    d = _pick(row, "trade_date")
    code = _pick(row, "code")
    act = _pick(row, "action")
    price = _pick(row, "price")
    qty = _pick(row, "qty")
    if d is None or code is None or act is None or price is None or qty is None:
        raise ValueError(f"缺列: {row!r}")
    try:
        p = float(str(price).replace(",", ""))
        q = int(float(str(qty).replace(",", "")))
    except (TypeError, ValueError):
        raise ValueError(f"价格/数量不是数字: {row!r}") from None
    if p <= 0 or q <= 0:
        raise ValueError(f"价格/数量需 >0: {row!r}")
    return {
        "trade_date": normalize_date(d),
        "code": str(code).strip(),
        "action": normalize_action(act),
        "price": p,
        "qty": q,
        "reason": str(_pick(row, "reason") or "").strip(),
    }


def parse_csv(text: str) -> list[dict]:
    """解析券商导出的 CSV 文本（容忍 BOM / 空行 / 中文表头）。"""
    text = (text or "").lstrip("\ufeff").strip()
    if not text:
        return []
    reader = csv.DictReader(io.StringIO(text))
    out: list[dict] = []
    for i, raw in enumerate(reader, start=2):
        if not any((v or "").strip() for v in raw.values() if isinstance(v, str)):
            continue
        try:
            out.append(normalize_row(raw))
        except ValueError as exc:
            raise ValueError(f"第 {i} 行: {exc}") from None
    return out


def import_trades(rows_or_csv: Any, dry_run: bool = False) -> dict:
    """导入实盘成交。返回 {total, imported, skipped, errors[], dry_run}。"""
    from app.core.database import SessionLocal
    from app.models.real_position import RealTrade
    from app.services.real_position_service import buy, sell
    from app.services.stock_service import resolve_ts_code

    rows = parse_csv(rows_or_csv) if isinstance(rows_or_csv, str) else [normalize_row(r) for r in rows_or_csv]
    rows = sorted(rows, key=lambda r: (r["trade_date"], r["code"]))

    db = SessionLocal()
    try:
        existing = {
            (t.ts_code, t.trade_date, t.action, round(float(t.price), 4), int(t.qty))
            for t in db.query(RealTrade).all()
        }
    finally:
        db.close()

    imported = skipped = 0
    errors: list[str] = []
    for r in rows:
        try:
            ts = resolve_ts_code(r["code"])
        except Exception:  # noqa: BLE001
            ts = None
        if ts is None:
            errors.append(f"{r['trade_date']} {r['code']}: 未找到股票")
            continue
        key = (ts, r["trade_date"], r["action"], round(float(r["price"]), 4), int(r["qty"]))
        if key in existing:
            skipped += 1
            continue
        if dry_run:
            imported += 1
            existing.add(key)
            continue
        if r["action"] == "buy":
            res = buy(ts, r["price"], r["qty"], r["trade_date"], note=r["reason"])
        else:
            res = sell(ts, r["price"], r["qty"], r["trade_date"], reason=r["reason"])
        if isinstance(res, dict) and res.get("error"):
            errors.append(f"{r['trade_date']} {r['code']} {r['action']}: {res['error']}")
            continue
        imported += 1
        existing.add(key)
    return {"total": len(rows), "imported": imported, "skipped": skipped,
            "errors": errors, "dry_run": bool(dry_run)}
