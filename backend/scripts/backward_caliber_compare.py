"""改前/改后对照：盘尾宝回溯因子 `pct_5d`/`pct_20d` 在两种口径下的差异。

**只读**（仅 SELECT，不写库、不改生产路径）。对应 DSH 裁定 B=选(A) 的
「先只做实现 + 改前/改后对照，不要直接切换生产路径」。

口径对照（`tail_service.py:1086-1089`）：
  - 旧：`r.close / closes[-n] - 1`（close 端点比值 ⇒ 跨除权日假暴跌）
  - 新：`backward_return_pct(hist + [r], n)`（`Π(1+pct_chg/100)` 沿历史反向累乘）

用法（务必显式指测试库，避免误读生产库）：
    DATABASE_URL=sqlite:///<...>/data/stock_tool_test.db \\
        .venv/Scripts/python.exe -m scripts.backward_caliber_compare 30
"""
import datetime as dt
import sys

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.kline import KlineDaily
from app.services.forward_return import backward_return_pct


def _old_caliber(r, closes: list, n: int) -> float | None:
    """旧口径：`r.close / closes[-n] - 1`（原样复刻 tail_service.py:1086-1089）。"""
    if len(closes) >= n + 1 and closes[-n] > 0 and r.close:
        return round((r.close / closes[-n] - 1) * 100, 2)
    return None


def compare(days: int = 30) -> dict:
    db = SessionLocal()
    try:
        dates = [
            d[0]
            for d in db.execute(
                select(KlineDaily.trade_date)
                .group_by(KlineDaily.trade_date)
                .order_by(KlineDaily.trade_date.desc())
                .limit(days)
            ).all()
        ]
        stat = {n: {"pairs": 0, "diff": 0, "max": 0.0, "worst": None} for n in (5, 20)}
        for date in dates:
            start = (dt.date.fromisoformat(date) - dt.timedelta(days=240)).isoformat()
            rows = db.execute(
                select(KlineDaily).where(KlineDaily.trade_date == date)
            ).scalars().all()
            hist = db.execute(
                select(KlineDaily)
                .where(KlineDaily.trade_date >= start, KlineDaily.trade_date < date)
            ).scalars().all()
            by_code: dict[str, list] = {}
            for x in hist:
                by_code.setdefault(x.ts_code, []).append(x)
            for k in by_code:
                by_code[k].sort(key=lambda z: z.trade_date)

            for r in rows:
                h = by_code.get(r.ts_code, [])
                if not h or not r.close:
                    continue
                closes = [x.close for x in h if x.close]
                for n in (5, 20):
                    old = _old_caliber(r, closes, n)
                    new = backward_return_pct(h + [r], n)
                    if old is None or new is None:
                        continue
                    s = stat[n]
                    s["pairs"] += 1
                    d = abs(new - old)
                    if d > 0.01:
                        s["diff"] += 1
                        if d > s["max"]:
                            s["max"] = round(d, 2)
                            s["worst"] = {
                                "date": date, "ts_code": r.ts_code,
                                "old": old, "new": new,
                                "close": r.close, "base_close": closes[-n],
                            }
        return {"dates": len(dates), "range": (dates[-1], dates[0]) if dates else None, "stat": stat}
    finally:
        db.close()


if __name__ == "__main__":
    n_days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    res = compare(n_days)
    print(f"对照区间: {res['range'][0]} ~ {res['range'][1]}（{res['dates']} 个交易日）")
    for n in (5, 20):
        s = res["stat"][n]
        pct = (s["diff"] / s["pairs"] * 100) if s["pairs"] else 0.0
        print(f"\npct_{n}d: 可比对 {s['pairs']} 行 | 差异(>0.01pp) {s['diff']} 行({pct:.2f}%) | 最大差 {s['max']}pp")
        if s["worst"]:
            w = s["worst"]
            print(f"  最坏一例: {w['date']} {w['ts_code']} 旧={w['old']}% 新={w['new']}% "
                  f"(close {w['close']} vs base {w['base_close']})")
