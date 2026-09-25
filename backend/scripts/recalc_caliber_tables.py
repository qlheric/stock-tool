"""多表前向收益口径重算（派单 `20260911-2150` 第②项）—— **默认只读干跑**。

覆盖表：`morning_pick` / `tail_pick` / `dragon_pick` / `watch_pick`
（`strategy_evolution` 已由 `recalc_forward_return_caliber.py` 处理：实测 1184 行 **0 处变化** = 已统一）。

口径：与 `app.services.forward_return` **完全一致** —— `Π(1+pct_chg/100)` 逐日累乘
（`pct_chg` 缺失时退化同日 `close/pre_close - 1`；窗口未满返回 None ⇒ 不写库，保持原语义）。
**禁用跨除权日的 close 端点比值**（`kline_daily.close` 是「前复权快照 + 之后裸价追加」混合序列）。

用法：
    python scripts/recalc_caliber_tables.py --out ../data/reports/caliber_recompute_20260911.csv
    python scripts/recalc_caliber_tables.py --apply --backup <已存在的备份文件>

`--apply` 强制要求 `--backup` 指向真实存在的文件（先留档再改库），否则拒绝执行。
"""
import argparse
import csv
import datetime as dt
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = str(Path(__file__).resolve().parents[2] / "data" / "stock_tool.db")
HORIZONS = (1, 3, 5)
# (表名, 日期键, 主键, 是否含派生派生列 r_1d/win_3d/hit_3d)
TABLES = [
    ("morning_pick", "pick_date", "id"),
    ("tail_pick", "pick_date", "id"),
    ("dragon_pick", "pick_date", "id"),
    ("watch_pick", "watch_date", "id"),
]


def _ratio(row) -> float | None:
    """单日收益小数（与 forward_return._day_ratio 同口径）。"""
    pct = row["pct_chg"]
    if pct is not None:
        return pct / 100.0
    close, pre = row["close"], row["pre_close"]
    if close and pre:
        return close / pre - 1.0
    return None


def _cum(klines, n: int) -> float | None:
    """前 n 个交易日累计收益%（逐日累乘）。窗口未满/数据缺失 ⇒ None。"""
    if len(klines) < n:
        return None
    cp = 1.0
    for k in klines[:n]:
        r = _ratio(k)
        if r is None:
            return None
        cp *= 1.0 + r
    return round((cp - 1.0) * 100, 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--apply", action="store_true", help="执行写库（默认只读干跑）")
    ap.add_argument("--backup", default="", help="--apply 必填：改前备份文件路径")
    ap.add_argument("--out", default="", help="对照 CSV 输出路径")
    ap.add_argument("--rollback-out", default="", help="回滚 SQL 输出路径")
    args = ap.parse_args()

    if args.apply and not (args.backup and Path(args.backup).exists()):
        print("[FAIL] --apply requires --backup <existing file>")
        return 2

    con = sqlite3.connect(f"file:{args.db}?mode={'rw' if args.apply else 'ro'}", uri=True)
    con.row_factory = sqlite3.Row

    all_changes = []   # CSV 行：表/主键/日期/字段/旧值/新值/差值
    upd_sql, roll_sql = [], []
    summary = []

    for table, dkey, pk in TABLES:
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        if not all(f"pct_{h}d" in cols for h in HORIZONS):
            print(f"[SKIP] {table}: 缺 pct_* 列")
            continue
        # 这四表均无派生列（r_1d/win_3d/hit_3d 只在 strategy_evolution）⇒ 只重算 pct_* 三列
        sel_cols = f"{pk}, ts_code, {dkey} AS d, pct_1d, pct_3d, pct_5d"
        rows = con.execute(f"SELECT {sel_cols} FROM {table}").fetchall()

        n_changed, n_skipped = 0, 0
        for e in rows:
            ts = e["ts_code"] or ""
            if not ts:
                n_skipped += 1
                continue
            kl = con.execute(
                "SELECT close, pct_chg, pre_close FROM kline_daily WHERE ts_code=?"
                " AND trade_date>? ORDER BY trade_date ASC LIMIT 5",
                (ts, e["d"]),
            ).fetchall()
            if not kl:
                n_skipped += 1
                continue
            new = {h: _cum(kl, h) for h in HORIZONS}
            row_changed = False
            for h in HORIZONS:
                old_v, new_v = e[f"pct_{h}d"], new[h]
                if old_v is None or new_v is None or abs(old_v - new_v) < 0.005:
                    continue
                all_changes.append({
                    "table": table, "pk": e[pk], "ts_code": ts, "date": e["d"],
                    "field": f"pct_{h}d", "old": old_v, "new": new_v,
                    "delta_pp": round(new_v - old_v, 2),
                })
                upd_sql.append(f"UPDATE {table} SET pct_{h}d = {new_v} WHERE {pk} = {e[pk]};")
                roll_sql.append(f"UPDATE {table} SET pct_{h}d = {old_v} WHERE {pk} = {e[pk]};")
                row_changed = True
            if row_changed:
                n_changed += 1
        summary.append((table, len(rows), n_changed, n_skipped))

    print(f"db: {args.db}")
    print("=== 逐表：行数 / 有变化 / 跳过(无K线) ===")
    for table, n, ch, sk in summary:
        print(f"  {table:16s} rows={n:4d}  changed={ch:4d}  skipped={sk:3d}")
    print(f"=== 变更明细合计 {len(all_changes)} 处 ===")
    for c in sorted(all_changes, key=lambda x: (x["table"], x["pk"])):
        print(f"  {c['table']} id={c['pk']} {c['date']} {c['ts_code']} {c['field']}: "
              f"{c['old']} -> {c['new']} ({c['delta_pp']:+}pp)")

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["table", "pk", "ts_code", "date", "field",
                                              "old", "new", "delta_pp"])
            w.writeheader()
            w.writerows(all_changes)
        print(f"[out] 对照 CSV -> {args.out}")
    if args.rollback_out:
        Path(args.rollback_out).write_text("\n".join(roll_sql) + "\n", encoding="utf-8")
        print(f"[out] 回滚 SQL -> {args.rollback_out}")

    if not args.apply:
        print("[DRY-RUN] 未改库。执行需 --apply --backup <备份文件>")
        return 0

    cur = con.cursor()
    for s in upd_sql:
        cur.execute(s)
    con.commit()
    print(f"[OK] 已更新 {len(upd_sql)} 处（{len(set((c['table'], c['pk']) for c in all_changes))} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
