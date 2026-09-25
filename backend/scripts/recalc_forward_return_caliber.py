"""前向收益口径重算（派单 `20260911-2015` 第 3 项 + `20260911-2150-caliber-remaining`）—— **默认只读干跑**。

作用：把各选股表现有 `pct_1d/3d/5d` 按新口径 `Π(1+pct_chg/100)` 重算，
给出改前/改后对照 + 对胜率/E(R) 的影响，并导出**可执行 UPDATE SQL 与回滚 SQL**。

覆盖表（派单 2150 §二.1 分级范围）：
  - ``strategy_evolution``（含派生 r_1d / win_3d / hit_3d）
  - ``morning_pick`` / ``tail_pick`` / ``dragon_pick`` / ``watch_pick``（同名 pct_*）

用法（改库需 `--apply`，默认 dry-run 不动一个字节）：

    python scripts/recalc_forward_return_caliber.py                     # 只读干跑
    python scripts/recalc_forward_return_caliber.py --apply --backup <备份>  # 执行（需先备份）
    python scripts/recalc_forward_return_caliber.py --apply --db <路径>      # 指定库（隔离库自测）

安全：`--apply` 前强制要求备份文件存在（`--backup <path>`），否则拒绝执行。
"""
import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_DB = str(Path(__file__).resolve().parents[2] / "data" / "stock_tool.db")
HORIZONS = (1, 3, 5)

# (表名, 选股日列, 是否含派生列 r_1d/win_3d/hit_3d, 分组列 or None, 是否有 risk_pct 列)
TARGETS = (
    ("strategy_evolution", "trade_date", True, "strategy_type", True),
    ("morning_pick", "pick_date", False, None, True),
    ("tail_pick", "pick_date", False, None, True),
    ("dragon_pick", "pick_date", False, None, False),
    ("watch_pick", "watch_date", False, None, False),
)


def _ratio(row):
    """单日收益小数：优先 pct_chg，缺失退化同日 close/pre_close-1（与 forward_return 一致）。"""
    pct = row["pct_chg"]
    if pct is not None:
        return pct / 100.0
    close, pre = row["close"], row["pre_close"]
    if close and pre:
        return close / pre - 1.0
    return None


def _cum(klines, n):
    """前 n 日累计收益%（逐日累乘）。"""
    if len(klines) < n:
        return None
    cp = 1.0
    for k in klines[:n]:
        r = _ratio(k)
        if r is None:
            return None
        cp *= 1.0 + r
    return round((cp - 1.0) * 100, 2)


def _old_close_cum(klines, n, base):
    """旧口径（close 端点比值），仅用于对照与「库值确为旧口径」的验证。"""
    if len(klines) < n or not base:
        return None
    return round((klines[n - 1]["close"] / base - 1) * 100, 2)


def scan_table(con, table, date_col, derived, group_col, has_risk):
    """扫描单表：返回 (rows, changed, unchanged, skipped, groups, redline)。

    ``redline`` = 库值非空且新口径可算的格子里，「库值 == 新口径 但 != 旧端点口径」的格数。
    该值 > 0 => 库值已是累乘口径（旧值不可得）；== 0 => 库值仍是旧端点口径（可导出留档）。
    """
    derived_cols = " r_1d, win_3d, hit_3d," if derived else ""
    gcol = f" {group_col}," if group_col else ""
    rcol = " risk_pct," if has_risk else " NULL as risk_pct,"
    rows = con.execute(
        f"select id, {date_col}, {gcol} ts_code, symbol, pct_1d, pct_3d, pct_5d,"
        f"{rcol}{derived_cols} rowid as _rid from {table} order by {date_col}"
    ).fetchall()

    changed, unchanged, skipped, redline = [], 0, 0, 0
    groups = {}
    for ev in rows:
        ts = ev["ts_code"] or ""
        if not ts:
            skipped += 1
            continue
        sel = con.execute(
            "select close, pct_chg, pre_close from kline_daily where ts_code=? and trade_date=?",
            (ts, ev[date_col]),
        ).fetchone()
        if sel is None:
            skipped += 1
            continue
        kl = con.execute(
            "select close, pct_chg, pre_close from kline_daily where ts_code=? and trade_date>?"
            " order by trade_date asc limit 5",
            (ts, ev[date_col]),
        ).fetchall()

        new = {h: _cum(kl, h) for h in HORIZONS}
        old = {h: _old_close_cum(kl, h, sel["close"]) for h in HORIZONS}

        # 库值是否确实等于旧口径（验证「改前 = 旧口径」这一前提）
        stored_matches_old = all(
            (ev[f"pct_{h}d"] is None and old[h] is None)
            or (ev[f"pct_{h}d"] is not None and old[h] is not None
                and abs(ev[f"pct_{h}d"] - old[h]) < 0.005)
            for h in HORIZONS
        )
        for h in HORIZONS:
            a, b, o = ev[f"pct_{h}d"], new[h], old[h]
            if a is not None and b is not None and abs(a - b) < 0.005 \
                    and o is not None and abs(a - o) >= 0.005:
                redline += 1

        real_changes = {
            h: (a, b) for h, (a, b) in ((h, (ev[f"pct_{h}d"], new[h])) for h in HORIZONS)
            if a is not None and b is not None and abs(a - b) >= 0.005
        }
        if real_changes:
            changed.append({
                "id": ev["id"], "date": ev[date_col], "ts_code": ts,
                "group": ev[group_col] if group_col else table,
                "changes": {f"pct_{h}d": {"old": a, "new": b, "delta_pp": round(b - a, 2)}
                            for h, (a, b) in real_changes.items()},
                "stored_equals_old_caliber": stored_matches_old,
                "risk_pct": ev["risk_pct"],
                "new_r_1d": (round(new[1] / ev["risk_pct"], 2)
                             if new[1] is not None and ev["risk_pct"] and ev["risk_pct"] > 0 else None),
                "new_win_3d": (1 if new[3] > 0 else 0) if new[3] is not None else None,
                "new_hit_3d": (1 if new[3] >= 3.0 else 0) if new[3] is not None else None,
                "old_r_1d": ev["r_1d"] if derived else None,
                "old_win_3d": ev["win_3d"] if derived else None,
                "old_hit_3d": ev["hit_3d"] if derived else None,
            })
        else:
            unchanged += 1

        g = groups.setdefault(ev[group_col] if group_col else table,
                              {"n": 0, "old_win": 0, "new_win": 0,
                               "old_sum": 0.0, "new_sum": 0.0, "cnt3": 0})
        if ev["pct_3d"] is not None and new[3] is not None:
            g["cnt3"] += 1
            g["old_win"] += 1 if ev["pct_3d"] > 0 else 0
            g["new_win"] += 1 if new[3] > 0 else 0
            g["old_sum"] += ev["pct_3d"]
            g["new_sum"] += new[3]
        g["n"] += 1
    return rows, changed, unchanged, skipped, groups, redline


def build_sql(table, changed, derived):
    """由扫描结果生成 UPDATE / 回滚 SQL（按 rowid 定位，不依赖自增 id 语义）。"""
    upd, rol = [], []
    for c in changed:
        sets, rol_sets = [], []
        for k, v in c["changes"].items():
            sets.append(f"{k} = {v['new']}")
            rol_sets.append(f"{k} = {v['old']}")
        if derived:
            if c["new_r_1d"] is not None and c["new_r_1d"] != c["old_r_1d"]:
                sets.append(f"r_1d = {c['new_r_1d']}")
                rol_sets.append(f"r_1d = {c['old_r_1d'] if c['old_r_1d'] is not None else 'NULL'}")
            if c["new_win_3d"] is not None and c["new_win_3d"] != c["old_win_3d"]:
                sets.append(f"win_3d = {c['new_win_3d']}")
                rol_sets.append(f"win_3d = {c['old_win_3d'] if c['old_win_3d'] is not None else 'NULL'}")
            if c["new_hit_3d"] is not None and c["new_hit_3d"] != c["old_hit_3d"]:
                sets.append(f"hit_3d = {c['new_hit_3d']}")
                rol_sets.append(f"hit_3d = {c['old_hit_3d'] if c['old_hit_3d'] is not None else 'NULL'}")
        upd.append(f"UPDATE {table} SET {', '.join(sets)} WHERE id = {c['id']};")
        rol.append(f"UPDATE {table} SET {', '.join(rol_sets)} WHERE id = {c['id']};")
    return upd, rol


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--apply", action="store_true", help="执行写库（默认只读）")
    ap.add_argument("--backup", default="", help="--apply 必填：改前备份文件路径")
    ap.add_argument("--out", default="", help="对照表 JSON 输出路径")
    ap.add_argument("--tables", default="", help="只跑指定表（逗号分隔），默认全部")
    args = ap.parse_args()

    if args.apply and not (args.backup and os.path.exists(args.backup)):
        print("[STOP] --apply 需 --backup <存在的备份文件>（先备份受影响行再改库）")
        return 2

    only = {t.strip() for t in args.tables.split(",") if t.strip()}
    targets = [t for t in TARGETS if not only or t[0] in only]

    con = sqlite3.connect(f"file:{args.db}?mode={'rw' if args.apply else 'ro'}", uri=True)
    con.row_factory = sqlite3.Row

    print(f"库: {args.db}")
    print(f"模式: {'APPLY' if args.apply else 'DRY-RUN'}")
    report = {"db": args.db, "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
              "backup": args.backup, "tables": {}}
    all_upd, all_rol = [], []

    for table, date_col, derived, group_col, has_risk in targets:
        rows, changed, unchanged, skipped, groups, redline = scan_table(
            con, table, date_col, derived, group_col, has_risk)
        upd, rol = build_sql(table, changed, derived)
        all_upd += upd
        all_rol += rol

        print(f"\n{'=' * 68}\n== {table} ==  总行数: {len(rows)} · 需改: {len(changed)}"
              f" · 无变化: {unchanged} · 跳过(无K线): {skipped}")
        if redline:
            print(f"   [警告] 库值已是累乘口径的格子数 = {redline} => 旧值不可得，留档无意义（勿当'改前'用）")
        print(f"  变化明细（>=0.005pp）:")
        for c in changed[:40]:
            for k, v in c["changes"].items():
                flag = "" if c["stored_equals_old_caliber"] else "  [!]库值!=旧端点口径"
                print(f"    id={c['id']} {c['date']} {c['ts_code']} {c['group']} "
                      f"{k}: {v['old']} -> {v['new']} ({v['delta_pp']:+}pp){flag}")
        if len(changed) > 40:
            print(f"    ...(余 {len(changed) - 40} 行见 JSON)")
        if groups and any(g["cnt3"] for g in groups.values()):
            print(f"  按分组：3 日胜率 / 均值 改前→改后")
            for st, g in sorted(groups.items()):
                if not g["cnt3"]:
                    continue
                ow, nw = g["old_win"] / g["cnt3"] * 100, g["new_win"] / g["cnt3"] * 100
                om, nm = g["old_sum"] / g["cnt3"], g["new_sum"] / g["cnt3"]
                print(f"    {st:24s} n3={g['cnt3']:4d}  胜率 {ow:5.1f}%→{nw:5.1f}% ({nw-ow:+.1f}pp)"
                      f"  E(R) {om:+.3f}%→{nm:+.3f}% ({nm-om:+.3f}pp)")
        report["tables"][table] = {
            "total": len(rows), "changed": changed, "unchanged": unchanged,
            "skipped": skipped, "redline_cells": redline, "update_sql": upd, "rollback_sql": rol,
        }
    report["update_sql"], report["rollback_sql"] = all_upd, all_rol

    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n对照表已落: {args.out}")

    if not args.apply:
        print(f"\n[DRY-RUN] 未改库。合计待改 {len(all_upd)} 行。执行需 --apply --backup <备份文件>")
        print("\n-- 回滚 SQL 预览（前 5 条）--")
        for s in all_rol[:5]:
            print("  " + s)
        return 0

    cur = con.cursor()
    for s in all_upd:
        cur.execute(s)
    con.commit()
    print(f"\n[OK] 已更新 {len(all_upd)} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
