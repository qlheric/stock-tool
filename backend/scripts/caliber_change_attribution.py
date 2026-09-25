"""重算变更归因：把「复权口径」与「base 退出 pct_* 计算」两条来源分开。

**只读**。对应 DSH 2026-09-12 00:2x 批复第 3 条：「单列一条差异来源 …… 必须与『复权口径』分开讲」。

⚠️ 先验真（与 DSH 表述不符，须纠偏）：
  `git diff` 实测 `_backfill_results` 的 base **fallback 链一字未动**
  （仍是 `sel_row.close → p.close → pre_close`），**不存在**「现固定选股日调整后收盘」；
  真正变的是 **`pct_1d/3d/5d` 不再经 base**：旧 `close_Nd/base - 1` → 新 `Π(1+pct_chg/100)`。
  `base` 现在**只服务 `max_5d`**。

归因判据 = **用留档旧值反推**（不靠读代码猜）：
  - `v_sel`  = `round((close_Nd / sel_row.close - 1)*100, 2)`（base = 选股日真实收盘）
  - `v_snap` = `round((close_Nd / pick.close  - 1)*100, 2)`（base = pick 快照价，可能错位）
  - 旧值 ≈ `v_sel`  ⇒ **纯复权**（旧 base 本来就对，差异只来自口径）
  - 旧值 ≈ `v_snap` ⇒ **复权 + base 错位**（两条来源叠加）
  - 都不匹配 ⇒ 旧值来源不可考（如由另一支回填函数写入），单列

用法：.venv/Scripts/python.exe -m scripts.caliber_change_attribution
"""
import csv
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = str(ROOT / "data" / "stock_tool.db")
DEFAULT_CSV = str(ROOT / "data" / "reports" / "caliber_recompute_20260911.csv")
TOL = 0.005  # 留档均为 round 2 位，取半个最小单位


def main() -> int:
    db = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB
    csv_path = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_CSV
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    print(f"db: {db}（只读）\ncsv: {csv_path}")

    with open(csv_path, encoding="utf-8-sig") as f:
        changes = list(csv.DictReader(f))
    print(f"变更格数: {len(changes)}\n")

    CATS = ("纯复权", "复权+base错位", "旧值来源不可考")
    per_table: dict[str, dict[str, int]] = {}
    for c in changes:
        table, ts, d = c["表名"], c["ts_code"], c["选股日"]
        n = int(c["字段"][-2])
        old = float(c["旧值"])
        pk = c["主键id"]
        sel = con.execute(
            "SELECT close FROM kline_daily WHERE ts_code=? AND trade_date=?", (ts, d)
        ).fetchone()
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        snap = None
        if "close" in cols:
            r = con.execute(f"SELECT close FROM {table} WHERE id={pk}").fetchone()
            snap = r["close"] if r else None
        kl = con.execute(
            "SELECT close FROM kline_daily WHERE ts_code=? AND trade_date>? ORDER BY trade_date ASC LIMIT 5",
            (ts, d),
        ).fetchall()
        cat = "旧值来源不可考"
        if len(kl) >= n and kl[n - 1]["close"]:
            cn = kl[n - 1]["close"]
            v_sel = round((cn / sel["close"] - 1) * 100, 2) if sel and sel["close"] else None
            v_snap = round((cn / snap - 1) * 100, 2) if snap else None
            if v_sel is not None and abs(old - v_sel) <= TOL:
                cat = "纯复权"
            elif v_snap is not None and abs(old - v_snap) <= TOL:
                cat = "复权+base错位"
        per_table.setdefault(table, {k: 0 for k in CATS})
        per_table[table][cat] += 1

    print("=== 逐表归因（按格 · 旧值反推）===")
    tot = {k: 0 for k in CATS}
    for t, kv in per_table.items():
        line = f"  {t:16s}"
        for k in CATS:
            tot[k] += kv[k]
            line += f" | {k} {kv[k]:3d}"
        print(line)
    print(f"\n=== 合计 ===  " + " | ".join(f"{k} {v}" for k, v in tot.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
