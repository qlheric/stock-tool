# -*- coding: utf-8 -*-
"""影子候选池**离线回放器**（2026-09-20 · ⑪ 埋点的配套件 · 只读）。

出处：决策件 `knowledge/decisions/2026-09-20-shadow-candidate-pool-instrumentation.md` §二④。

用途：从 `shadow_pool.db` 的 `pool` 表读某日（或区间）的候选池 ⇒ **按事前写死的反向分**重算影子榜
      ⇒ 与真实榜（`in_real_top = 1`）对照 ⇒ **完全不依赖 live 服务**（不需要 screener、不需要信号分重算）。

口径（**逐字，不许改**，`§二④`）：
    shadow_score = -r60_rank - r20_rank + amt_rank

**只读**：以 `mode=ro` 打开 SQLite，任何情况下不写入（也不写 `stock-tool\\data\\`）。

用法（在 `stock-tool` 根目录）：
    py -3 backend/scripts/shadow_pool_replay.py --date 2026-09-21
    py -3 backend/scripts/shadow_pool_replay.py --from 2026-09-21 --to 2026-09-25
    py -3 backend/scripts/shadow_pool_replay.py --date 2026-09-21 --source screener_breakout
    py -3 backend/scripts/shadow_pool_replay.py --db <临时库> --date 2026-09-21
（`--db` 默认生产落点 `G:\\workagent1\\shadow_pool\\shadow_pool.db`；自测/阳性对照时指向临时库。）
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

# 本件有字符串形态 SystemExit ⇒ 消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_DB = r"G:\workagent1\shadow_pool\shadow_pool.db"
DEFAULT_TOP = 10


def load_rows(db: str, date_from: str, date_to: str, source: str | None) -> list[dict]:
    """只读读池（按日期区间 + 可选 source 过滤）。"""
    if not os.path.exists(db):
        raise SystemExit("池库不存在：%s（埋点尚未跑过任何一轮？）" % db)
    sql = ("SELECT date, ts_code, source, name, signal_score, refine_score, trend_level, "
           "r60, r20, amt20, r60_rank, r20_rank, amt_rank, in_real_top, written_at "
           "FROM pool WHERE date >= ? AND date <= ?")
    args: list = [date_from, date_to]
    if source:
        sql += " AND source = ?"
        args.append(source)
    sql += " ORDER BY date, source, ts_code"
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True, timeout=30)
    try:
        cols = [d[0] for d in con.execute(sql, args).description]
        return [dict(zip(cols, r)) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def shadow_score(row: dict) -> float:
    """事前写死的反向分 —— **逐字**（决策件 §二④），影子期内不许改。"""
    return -row["r60_rank"] - row["r20_rank"] + row["amt_rank"]


def replay_group(rows: list[dict], top_n: int = DEFAULT_TOP) -> dict:
    """单组（同一 date + source）回放：重算影子榜并与真实榜对照。"""
    real = sorted([r for r in rows if r["in_real_top"]], key=lambda r: r["ts_code"])
    shadow = sorted(rows, key=lambda r: (-shadow_score(r), r["ts_code"]))[:top_n]
    real_codes = [r["ts_code"] for r in real]
    shadow_codes = [r["ts_code"] for r in shadow]
    return {
        "date": rows[0]["date"],
        "source": rows[0]["source"],
        "n_pool": len(rows),
        "real": real_codes,
        "shadow": shadow_codes,
        "overlap": len(set(real_codes) & set(shadow_codes)),
        "shadow_only": [c for c in shadow_codes if c not in set(real_codes)],
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="影子候选池离线回放器（只读）")
    ap.add_argument("--db", default=DEFAULT_DB, help="池库路径（默认生产落点）")
    ap.add_argument("--date", help="单个交易日 YYYY-MM-DD")
    ap.add_argument("--from", dest="date_from", help="起始日（含）")
    ap.add_argument("--to", dest="date_to", help="结束日（含）")
    ap.add_argument("--source", help="只回放某入口（screener_<id> / industry_* / morning）")
    ap.add_argument("--top", type=int, default=DEFAULT_TOP, help="影子榜取前 N（默认 10）")
    ap.add_argument("--csv", help="另存逐行明细到该 CSV（可选；**只写你指定的路径**）")
    args = ap.parse_args(argv)

    d1 = args.date or args.date_from
    d2 = args.date or args.date_to or d1
    if not d1:
        ap.error("须给 --date 或 --from/--to")

    rows = load_rows(args.db, d1, d2, args.source)
    if not rows:
        print("该条件下池为空：%s ~ %s%s" % (d1, d2, (" / source=%s" % args.source) if args.source else ""))
        return 0

    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["date"], r["source"]), []).append(r)

    print("池库：%s\n区间：%s ~ %s%s\n组数：%d\n" % (
        args.db, d1, d2, (" / source=%s" % args.source) if args.source else "", len(groups)))
    for key in sorted(groups):
        g = replay_group(groups[key], args.top)
        print("[%s · %s] 池 %d 只 | 真实榜 %d | 影子榜 %d | 重合 %d" % (
            g["date"], g["source"], g["n_pool"], len(g["real"]), len(g["shadow"]), g["overlap"]))
        print("  真实榜: %s" % ",".join(g["real"]))
        print("  影子榜: %s" % ",".join(g["shadow"]))
        print("  影子独有: %s\n" % (",".join(g["shadow_only"]) or "（无）"))

    if args.csv:
        import csv
        with open(args.csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "source", "ts_code", "name", "signal_score", "refine_score",
                        "trend_level", "r60_rank", "r20_rank", "amt_rank", "shadow_score", "in_real_top"])
            for key in sorted(groups):
                for r in sorted(groups[key], key=lambda x: (-shadow_score(x), x["ts_code"])):
                    w.writerow([r["date"], r["source"], r["ts_code"], r["name"], r["signal_score"],
                                r["refine_score"], r["trend_level"], r["r60_rank"], r["r20_rank"],
                                r["amt_rank"], round(shadow_score(r), 6), r["in_real_top"]])
        print("明细已写出：%s" % args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
