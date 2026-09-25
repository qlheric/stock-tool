# -*- coding: utf-8 -*-
"""9-08 K线手动补拉（腾讯源）——新浪主源故障时的紧急通道（2026-09-08 DSH 立）。
用法：backend 下 .venv\Scripts\python.exe -X utf8 ..\scripts\fetch_kline_0908_tencent.py [limit]
幂等：upsert_kline_daily 存在即跳过；限速 0.4s/只；进度每 100 只打印。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import akshare as ak
from sqlalchemy import text

from app.core.database import SessionLocal
from app.models.stock import StockBasic
from app.services.ingest import upsert_kline_daily

TARGET = "2026-09-08"


def market_prefix(symbol: str) -> str:
    if symbol.startswith(("6", "9")):
        return "sh"
    if symbol.startswith(("4", "8")):
        return "bj"
    return "sz"


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    db = SessionLocal()
    query = db.query(StockBasic).filter(StockBasic.is_active == 1)
    stocks = query.limit(limit).all() if limit else query.all()
    done = fail = 0
    try:
        for i, s in enumerate(stocks):
            try:
                # skip stocks already holding today's row (resume mode: only fetch missing)
                exists = db.execute(
                    text("SELECT id FROM kline_daily WHERE ts_code=:ts AND trade_date=:td LIMIT 1"),
                    {"ts": s.ts_code, "td": TARGET},
                ).first()
                if exists is not None:
                    continue
                df = None
                for attempt in ("sina", "tx"):
                    try:
                        if attempt == "sina":
                            df = ak.stock_zh_a_daily(symbol=market_prefix(s.symbol) + s.symbol, start_date=TARGET, end_date=TARGET, adjust="")
                        else:
                            df = ak.stock_zh_a_hist_tx(symbol=market_prefix(s.symbol) + s.symbol, start_date=TARGET, end_date=TARGET, adjust="")
                        if df is not None and len(df):
                            break
                    except Exception:
                        df = None
                if df is not None and len(df):
                    recs = []
                    for _, r in df.iterrows():
                        amount = r.get("amount")
                        recs.append({
                            "trade_date": TARGET,
                            "open": float(r["open"]),
                            "high": float(r["high"]),
                            "low": float(r["low"]),
                            "close": float(r["close"]),
                            "vol": float(r.get("volume") or r.get("vol") or 0),
                            "amount": float(amount) if amount is not None and str(amount) not in ("", "nan") else None,
                        })
                    done += upsert_kline_daily(db, s.ts_code, recs)
            except Exception:  # noqa: BLE001
                fail += 1
            if (i + 1) % 100 == 0:
                print(f"progress {i + 1}/{len(stocks)} done={done} fail={fail}", flush=True)
            time.sleep(0.05)
        print(f"FINISH done={done} fail={fail}", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
