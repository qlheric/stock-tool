# -*- coding: utf-8 -*-
"""影子实验评估（2026-09-19 DSH 立）—— 按**事前写死**的判据报进度，不改规则

设计件：`AI-Suggestions/2026-09-19-精选层影子实验设计-dsh.md` §四（判据开工前写死）。
本脚本：读影子台账 → 给每笔补 **5 日**前向收益（成熟才算）→ 报「真实榜 vs 影子榜」的累计对比与判据进度。
**只读**；输出追加到 `refine_shadow/report.md`（**不写 `stock-tool\\data\\`**）。

用法: python dsh_shadow_report.py [--date-from YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import os
import sqlite3

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
SHADOW_DIR = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts\refine_shadow"
LEDGER = os.path.join(SHADOW_DIR, "shadow_ledger.csv")
REPORT = os.path.join(SHADOW_DIR, "report.md")

# ---- 事前写死的判据（设计件 §四；**不许改**）----
WINDOW_DAYS = 30
MIN_PER_SIDE = 200
EDGE = 0.30          # %/笔
SEGMENTS = 6
SEG_MIN_OK = 4


def fwd5_map(con, date: str) -> dict:
    """该交易日入选票的 5 日前向收益（%）：close[t+5]/close[t]−1；不足 5 日 ⇒ 未成熟（不入表）。"""
    days = [r[0] for r in con.execute(
        "SELECT DISTINCT trade_date FROM kline_daily WHERE trade_date >= ? ORDER BY trade_date LIMIT 7",
        (date,))]
    if len(days) < 6:
        return {}
    d0, d5 = days[0], days[5]
    p0 = dict(con.execute("SELECT ts_code, close FROM kline_daily WHERE trade_date=?", (d0,)))
    p5 = dict(con.execute("SELECT ts_code, close FROM kline_daily WHERE trade_date=?", (d5,)))
    out = {}
    for c, a in p0.items():
        b = p5.get(c)
        if a and b and a > 0:
            out[c] = (b / a - 1.0) * 100.0
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date-from", default="")
    a = ap.parse_args()
    if not os.path.exists(LEDGER):
        print("[影子] 台账不存在（尚未有形如 %s 的记录）" % LEDGER)
        return 0
    rows = io.open(LEDGER, encoding="utf-8").read().splitlines()
    hdr, body = rows[0].split(","), rows[1:]
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True, timeout=120)
    real, shadow, per_day = [], [], []
    for line in body:
        f = line.split(",")
        if len(f) < 6:
            continue
        d = f[0]
        if a.date_from and d < a.date_from:
            continue
        fw = fwd5_map(con, d)
        if not fw:
            continue                     # 未成熟（5 日未走完）
        rc = [c for c in f[4].split(";") if c in fw]
        sc = [c for c in f[5].split(";") if c in fw]
        r = sum(fw[c] for c in rc) / len(rc) if rc else None
        s = sum(fw[c] for c in sc) / len(sc) if sc else None
        if r is None or s is None:
            continue
        real += [fw[c] for c in rc]
        shadow += [fw[c] for c in sc]
        per_day.append((d, r, s))
    con.close()

    L = []
    L.append("\n## 影子评估 %s（样本：成熟日 %d 天）" % (
        dt.datetime.now().strftime("%Y-%m-%d %H:%M"), len(per_day)))
    if not real or not shadow:
        L.append("  尚无成熟样本（需 5 个交易日后）。")
    else:
        mr, ms = sum(real) / len(real), sum(shadow) / len(shadow)
        L.append("  | 面 | 笔数 | 5 日均值% |")
        L.append("  |:--|--:|--:|")
        L.append("  | **真实榜** | %d | %+.3f |" % (len(real), mr))
        L.append("  | **影子榜** | %d | %+.3f |" % (len(shadow), ms))
        L.append("  | 差（影子−真实） | — | **%+.3f** |" % (ms - mr))
        # 判据 A：幅度
        okA = (ms - mr) >= EDGE
        # 判据 B：按周切 SEG 段，影子不差于真实的段数
        n = len(per_day)
        seg = max(1, n // SEGMENTS)
        ok_cnt = 0
        for i in range(0, n, seg):
            g = per_day[i:i + seg]
            if g and sum(x[2] for x in g) / len(g) >= sum(x[1] for x in g) / len(g):
                ok_cnt += 1
        okB = ok_cnt >= SEG_MIN_OK
        okN = len(real) >= MIN_PER_SIDE and len(shadow) >= MIN_PER_SIDE
        L.append("")
        L.append("  **判据进度（事前写死 · 不许改）**")
        L.append("  - 样本门（每边 ≥%d 笔）：真实 %d / 影子 %d ⇒ **%s**" % (
            MIN_PER_SIDE, len(real), len(shadow), "满足" if okN else "未满足"))
        L.append("  - 判据 A（影子−真实 ≥ %+.2f%%/笔）：%+.3f ⇒ **%s**" % (
            EDGE, ms - mr, "满足" if okA else "未满足"))
        L.append("  - 判据 B（按周切 %d 段，影子 ≥ 真实的段数 ≥%d）：%d/%d ⇒ **%s**" % (
            SEGMENTS, SEG_MIN_OK, ok_cnt, (n + seg - 1) // seg if seg else 0,
            "满足" if okB else "未满足"))
        if okN and okA and okB:
            L.append("  ⇒ **两条判据均满足 ⇒ 报老大「建议切」**")
        elif okN and (okA or okB):
            L.append("  ⇒ 只满足一条 ⇒ **报「证据不足，续跑一个 30 日窗」（最多续一次）**")
        elif okN:
            L.append("  ⇒ **两条都不满足 ⇒ 报「否」、结题**")
        else:
            L.append("  ⇒ 样本未满 ⇒ 继续观察（**不提前判**）")
    with io.open(REPORT, "a", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("\n[写入] %s" % REPORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
