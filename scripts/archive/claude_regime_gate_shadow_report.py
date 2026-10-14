# -*- coding: utf-8 -*-
"""环境闸门影子报告 —— 2026-09-11 P0 单配套（回答「如果闸门生效，会少做多少单」）。

数据源（**全部只读，`mode=ro`**，默认生产库）：
  1. `regime_gate_shadow`：执行器上线后累积的候选 × 闸门判定（首选，含当时档案）；
  2. `shadow_pick`：更早的候选底座（只有 `regime`，无判定）→ 用**当前**档案回填判定，
     用于回答"如果闸门早些生效"的**回填口径**。表不存在时自动跳过。

两个口径在报告里**分列**、不混算（回填口径会被后来的档案变更污染，必须标明）。

用法：
    backend/.venv/Scripts/python.exe scripts/claude_regime_gate_shadow_report.py [--db 路径] [--settle]

`--settle`：对被拦单 join `kline_daily` 结算前向收益（成本 0.2% 双向，口径同 exit_rules），
给出「少亏 / 少赚多少」；数据未到（T+N 未收盘）的单计为「待结算」而非 0。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'G:\workagent1\stock-tool\backend')

PROD_DB = 'G:/workagent1/stock-tool/data/stock_tool.db'
# 对照口径：当前档案 + 派单参照 strict + 实证候选 ebb_only(只剔退潮)
PROFILES = {
    'momentum(现行档)': ('momentum', ('高潮',)),
    'strict(派单参照)': ('lowturn', ('冰点', '退潮')),
    'ebb_only(实证候选)': ('lowturn', ('退潮',)),
    'off(全时段基准)': ('lowturn', ()),
}


def _table_exists(con, name: str) -> bool:
    return bool(con.execute(
        "select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone())


def _load(con):
    """返回 [(source, date, strategy, ts_code, regime, score)]。"""
    rows = []
    if _table_exists(con, 'regime_gate_shadow'):
        rows += [('执行器(逐票)', *r) for r in con.execute(
            "select date, strategy, ts_code, regime, score from regime_gate_shadow")]
    if _table_exists(con, 'shadow_pick'):
        rows += [('回填(shadow_pick)', *r) for r in con.execute(
            "select date, strategy, ts_code, regime, score_old from shadow_pick")]
    return rows


def _settle(con, rows, hold: int):
    """对被拦单结算前向收益（入场=次日开盘，出场=第 hold 日收盘，双向成本 0.2%）。

    口径对齐 exit_rules 的简化版（无止损）：数据不足 → None（待结算），**不按 0 计**。
    """
    out = {}
    for src, date, strategy, code, regime, score in rows:
        bars = con.execute(
            "select trade_date, open, close from kline_daily where ts_code=? and trade_date>? "
            "order by trade_date limit ?", (code, date, hold)).fetchall()
        if len(bars) < hold:
            out[(date, strategy, code)] = None
            continue
        entry, exit_ = bars[0][1], bars[-1][2]
        if not entry or not exit_:
            out[(date, strategy, code)] = None
            continue
        out[(date, strategy, code)] = (exit_ / entry - 1.0) - 0.002
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=PROD_DB)
    ap.add_argument('--settle', action='store_true', help='结算前向收益（需 hold 日后的行情）')
    ap.add_argument('--hold', type=int, default=5, help='结算持有天数（默认 mid=5）')
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print('[ERR] 库不存在: %s' % args.db)
        return 2
    con = sqlite3.connect('file:%s?mode=ro' % args.db, uri=True)
    rows = _load(con)
    if not rows:
        print('无影子数据（regime_gate_shadow / shadow_pick 均为空或不存在）')
        return 0

    by_src = defaultdict(int)
    for src, *_ in rows:
        by_src[src] += 1
    print('影子候选总数 %d ｜ %s' % (len(rows), dict(by_src)))
    dates = sorted({r[1] for r in rows})
    print('覆盖日期 %d 天：%s ~ %s' % (len(dates), dates[0], dates[-1]))
    print('\n⚠️ 「回填」口径 = 用**当前**档案给旧候选补判，会被后来的档案变更污染，仅供参考。')

    settled = _settle(con, rows, args.hold) if args.settle else {}

    for label, (_direction, stopped) in PROFILES.items():
        hit = [r for r in rows if r[4] in stopped]
        n_all, n_hit = len(rows), len(hit)
        print('\n=== %s ｜ 停手态 %s ===' % (label, list(stopped) or '（无）'))
        print('  本该拦 %d / %d 单 = %.1f%%' % (n_hit, n_all, 100.0 * n_hit / n_all if n_all else 0.0))
        per = defaultdict(lambda: [0, 0])
        for src, date, strategy, code, regime, score in rows:
            per[(date, strategy)][0] += 1
            if regime in stopped:
                per[(date, strategy)][1] += 1
        for k in sorted(per):
            a, b = per[k]
            print('    %s %-18s 候选 %3d ｜ 该拦 %3d' % (k[0], k[1], a, b))
        if args.settle and hit:
            vals = [settled.get((r[1], r[2], r[3])) for r in hit]
            done = [v for v in vals if v is not None]
            pend = len(vals) - len(done)
            if done:
                er = sum(done) / len(done)
                print('  被拦单结算(hold=%d,成本后)：已结算 %d ｜ 待结算 %d ｜ 均值 %+.3f%%/单 ｜ 合计影响 %+.1f%%'
                      % (args.hold, len(done), pend, 100 * er, 100 * sum(done) / n_all))
            else:
                print('  被拦单结算：全部待结算（T+%d 行情未到）' % args.hold)
    con.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
