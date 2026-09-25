"""回填 strategy_evolution 的止损字段（给无止损字段的策略补全）。

背景（2026-09-22）：三件套接入只覆盖 morning/tail；其余策略（screener_*/industry/watch_*）
的 `strategy_evolution` 记录 `stop_price=None` ⇒ 无法执行「破位快止损」，模拟盘/终极策略
只能从 2 个策略选股。

治法：用**当日 kline close** 作入场价 + `stop_for_strategy` 分线止损算止损价。
口径与 `evolution_service._fill_risk_fields`（新记录自动补全）**同源**，本脚本补历史。

用法：
  python dsh_backfill_stop_price.py                 # dry-run（只报告，不写）
  python dsh_backfill_stop_price.py --apply         # 写库
  python dsh_backfill_stop_price.py --date 2026-09-22 --apply
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func

from app.core.database import SessionLocal
from app.models.evolution import StrategyEvolution
from app.models.kline import KlineDaily
from app.services.three_piece_config import stop_for_strategy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="指定日期（默认全部历史）")
    ap.add_argument("--apply", action="store_true", help="写库（默认 dry-run）")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        q = db.query(StrategyEvolution).filter(StrategyEvolution.stop_price.is_(None))
        if args.date:
            q = q.filter(StrategyEvolution.trade_date == args.date)
        rows = q.all()
        print(f"待补全 {len(rows)} 条（stop_price 为空）")

        # 批量取 kline close：{(ts_code, date): close}
        need = {(r.ts_code, r.trade_date) for r in rows if r.ts_code}
        if not need:
            print("无可补全（ts_code 为空）")
            return
        dates = {d for _, d in need}
        codes = {c for c, _ in need}
        kro = (
            db.query(KlineDaily.ts_code, KlineDaily.trade_date, KlineDaily.close)
            .filter(KlineDaily.trade_date.in_(list(dates)), KlineDaily.ts_code.in_(list(codes)))
            .all()
        )
        close_map = {(ts, td): c for ts, td, c in kro if c is not None}

        filled = 0
        for r in rows:
            close = close_map.get((r.ts_code, r.trade_date))
            if close is None or close <= 0:
                continue
            sl = stop_for_strategy(r.strategy_type)
            r.entry_price = round(float(close), 2)
            r.stop_price = round(float(close) * (1 + sl), 2)
            r.risk_pct = round(abs(sl) * 100, 2)
            filled += 1
        print(f"可补全 {filled} 条 / 缺 kline {len(rows) - filled} 条")
        if args.apply and filled:
            db.commit()
            print(f"✅ 已写库 {filled} 条")
        elif not args.apply:
            db.rollback()
            print("（dry-run 未写库；加 --apply 生效）")
    finally:
        db.close()


if __name__ == "__main__":
    main()
