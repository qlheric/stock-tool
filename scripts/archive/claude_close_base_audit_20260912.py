"""P0（20260912-1145 派单）复现脚本：pick 表 `close` 字段写入基准核查 + 同名字段全库排查。

只读：生产库一律 `mode=ro`（URI），不改数据、不改生产代码。
判据三层（由弱到强）：
  L1 精确等值率  —— close 是否 == 选股日收盘 / 是否 == 次日收盘（总体统计，最强）
  L2 区间命中率  —— close 落在选股日 [low,high] 还是次日区间（有重叠盲区，仅作旁证）
  L3 决定性样本  —— 只取两日区间【不相交】的行，命中哪一日（无歧义子集）
  L4 base 归因   —— 用旧口径（端点比值 close_{t+n}/close）反推旧值，与库内新口径对比，
                   差异行再按 close 是否等于真实选股日收盘 拆成「纯复权」/「base 错位」

用法：uv run python scripts/claude_close_base_audit_20260912.py
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from pathlib import Path

DB = "file:" + str(Path(__file__).resolve().parents[1] / "data" / "stock_tool.db") + "?mode=ro"
OUT = Path(__file__).resolve().parents[1] / "data" / "reports" / "close_base_audit_20260912.json"
TOL = 0.5  # 百分比容差（库内多为 2 位小数）

# (表名, 日期列, 判定用「选股日」语义)
TABLES = [
    ("dragon_pick", "pick_date"),
    ("morning_pick", "pick_date"),
    ("tail_pick", "pick_date"),
    ("watch_pick", "watch_date"),
]


def main() -> None:
    con = sqlite3.connect(DB, uri=True)
    cur = con.cursor()

    def kday(code: str, d: str):
        """选股日 K 线 (trade_date,open,high,low,close,pre_close)。"""
        return cur.execute(
            "SELECT trade_date,open,high,low,close,pre_close FROM kline_daily "
            "WHERE ts_code=? AND trade_date=?",
            (code, d),
        ).fetchone()

    def knext(code: str, d: str):
        """选股日之后第一条 K 线（可能非「自然次日」，遇停牌即后移）。"""
        return cur.execute(
            "SELECT trade_date,open,high,low,close,pre_close FROM kline_daily "
            "WHERE ts_code=? AND trade_date>? ORDER BY trade_date LIMIT 1",
            (code, d),
        ).fetchone()

    def krange(code: str, d: str, n: int):
        """选股日之后 n 条 K 线（升序），用于复算前向收益。"""
        return cur.execute(
            "SELECT trade_date,close,pre_close,pct_chg FROM kline_daily "
            "WHERE ts_code=? AND trade_date>? ORDER BY trade_date LIMIT ?",
            (code, d, n),
        ).fetchall()

    report: dict = {"db": DB, "tables": {}}

    for tab, dcol in TABLES:
        cols = [r[1] for r in cur.execute(f"PRAGMA table_info({tab})")]
        has_created = "created_at" in cols
        sel = f"SELECT id,ts_code,{dcol},close{',created_at' if has_created else ''} FROM {tab} WHERE close IS NOT NULL"
        rows = cur.execute(sel).fetchall()

        # ---- L1 精确等值率（tolerance 内视为等值）----
        eq_pick = eq_next = 0
        bias: list[float] = []
        disconnected = {"pick": 0, "next": 0, "none": 0}  # L3
        attribution = {"复权only": 0, "base错位": 0, "两者皆非": 0}  # L4
        n_cmp = 0

        for r in rows:
            rid, code, d, c = r[0], r[1], r[2], r[3]
            kd = kday(code, d)
            kn = knext(code, d)
            if not kd or not c:
                continue
            n_cmp += 1
            _, o, h, l, kc, pc = kd
            if kc and abs(c - kc) <= 0.006:
                eq_pick += 1
            if kn and kn[4] and abs(c - kn[4]) <= 0.006:
                eq_next += 1
            if kc:
                bias.append(100 * (c / kc - 1))

            # ---- L3 决定性样本：两日区间不相交 ----
            if kn:
                # kn = (trade_date, open, high, low, close, pre_close) → high=idx2, low=idx3
                n_lo, n_hi = kn[3], kn[2]
                if h < n_lo or n_hi < l:
                    if l <= c <= h:
                        disconnected["pick"] += 1
                    elif n_lo <= c <= n_hi:
                        disconnected["next"] += 1
                    else:
                        disconnected["none"] += 1

            # ---- L4 base 归因（仅对已有 pct_* 的表有意义）----
            if "pct_1d" in cols:
                krows = krange(code, d, 5)
                if krows and kc:
                    for n, col in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
                        if len(krows) < n:
                            continue
                        stored = cur.execute(
                            f"SELECT {col} FROM {tab} WHERE id=?", (rid,)
                        ).fetchone()[0]
                        if stored is None:
                            continue
                        old_v = 100 * (krows[n - 1][1] / c - 1)  # 旧口径：端点比值，base=c
                        if abs(old_v - stored) <= TOL:
                            continue  # 新旧一致，无差异可归因
                        # 有差异：base 若正确则差异只能来自复权
                        if abs(c / kc - 1) * 100 <= 0.5:
                            attribution["复权only"] += 1
                        else:
                            attribution["base错位"] += 1

        stats = {
            "n": len(rows),
            "n_compared": n_cmp,
            "eq_pickday_close": eq_pick,
            "eq_nextday_close": eq_next,
            "bias_vs_pickday_close_pct": {
                "median": round(statistics.median(bias), 3) if bias else None,
                "mean": round(statistics.mean(bias), 3) if bias else None,
                "within_0.5pct": sum(1 for b in bias if abs(b) < 0.5),
                "abs_gt_2pct": sum(1 for b in bias if abs(b) > 2),
            },
            "decisive_disjoint_range": disconnected,
            "attribution_L4": attribution,
        }
        report["tables"][tab] = stats

        print(f"\n== {tab} (n={len(rows)}) ==")
        print(f"  L1 等于选股日收盘 {eq_pick}/{n_cmp} = {100*eq_pick/max(n_cmp,1):.1f}%"
              f" | 等于次日收盘 {eq_next}/{n_cmp} = {100*eq_next/max(n_cmp,1):.1f}%")
        b = stats["bias_vs_pickday_close_pct"]
        print(f"  L1 偏差(vs 选股日收盘) 中位 {b['median']}% 均值 {b['mean']}%"
              f" | ±0.5% 内 {b['within_0.5pct']} | >2% {b['abs_gt_2pct']}")
        print(f"  L3 决定性样本 {disconnected}  (命中选股日 {disconnected['pick']} / 命中次日 {disconnected['next']})")
        if attribution:
            print(f"  L4 差异归因 {attribution}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n原始输出已落盘: {OUT}")
    con.close()


if __name__ == "__main__":
    main()
