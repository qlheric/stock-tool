"""盘前巡检（2026-09-25 补跑）— 期货/指数腿源侧就绪探针（只读，不写库）。

用途：在补拉 `futures_daily` / 现货指数 K 线之前，先证明**源侧已有 09-24 数据**。
若源侧未就绪 ⇒ 不补（宁缺毋滥）。

只读保证：本脚本只调用采集适配器的取数函数并打印，不打开 DB 写事务、不 upsert。
"""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.collectors.akshare_adapter import AkshareAdapter  # noqa: E402
from app.collectors.fund_adapter import FundAdapter  # noqa: E402
from app.services.fetch_ext_service import FUTURES_INDEX_MAP  # noqa: E402

START = (dt.date.today() - dt.timedelta(days=30)).strftime("%Y-%m-%d")


def main() -> None:
    print(f"[probe] window start = {START}")
    ka = AkshareAdapter()
    fa = FundAdapter()

    print("=== 现货指数 ===")
    for fut_code, (index_code, sina_symbol) in FUTURES_INDEX_MAP.items():
        try:
            recs = ka.get_index_daily(sina_symbol, START) or []
            dates = sorted(str(r.get("trade_date")) for r in recs if r.get("trade_date"))
            print(
                f"{index_code} ({sina_symbol}) [{fut_code}] n={len(recs)} "
                f"min={dates[0] if dates else '-'} max={dates[-1] if dates else '-'}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{index_code} ({sina_symbol}) [{fut_code}] FAIL {type(exc).__name__}: {exc}")

    print("=== 期货主连 ===")
    for fut_code in FUTURES_INDEX_MAP:
        try:
            recs = fa.get_futures_main(fut_code, START) or []
            dates = sorted(str(r.get("trade_date")) for r in recs if r.get("trade_date"))
            print(
                f"{fut_code} n={len(recs)} "
                f"min={dates[0] if dates else '-'} max={dates[-1] if dates else '-'}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{fut_code} FAIL {type(exc).__name__}: {exc}")

    print("[probe] done (read-only)")


if __name__ == "__main__":
    main()
