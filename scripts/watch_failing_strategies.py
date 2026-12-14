# -*- coding: utf-8 -*-
r"""策略失效警戒（老大 2026-11-26 拍板「加上吧」）。

背景：2026-11-25 盘点发现 价值精选（近 10 日胜率 5.7%）、早盘宝（10%）、微龙（15.7%）
已经难看到像失效，但旧策略五对照组按 2026-10-28 口径**不许停**（它们是交叉验证对照组）。
所以不砍，只做**点名**：某策略连续 N 个交易日的 5 日胜率都低于阈值 ⇒ 在监听里点名，
逼着人看一眼「是行情问题还是策略真失效」，而不是等它悄悄拖到年底。

口径：
  · 数据源 = `strategy_evolution`（实盘记录，与三线仪表盘同源）
  · 某日某策略胜率 = 该日该策略记录里 pct_5d > 0 的占比
  · 只看「最近 N 个有数据的交易日」，且每日样本 >= MIN_SAMPLES 才计（防小样本误报）
  · 警戒条件 = 最近 N 日胜率**全部** < THRESHOLD

用法：
  python scripts/watch_failing_strategies.py                 # 默认 N=3, 阈值 15%
  python scripts/watch_failing_strategies.py --days 3 --threshold 15 --min-samples 10
  python scripts/watch_failing_strategies.py --json          # 机读（供监听脚本消费）

退出码：0=无警戒；1=有警戒（便于定时任务/脚本判定）。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "stock_tool.db"

# 只看这些「旧策略对照组」（新策略=必胜引擎不在此列，它走 60 日观察期）
WATCHED = [
    "morning", "tail", "microdragon",
    "screener_value_pick", "screener_quality_growth", "screener_pullback",
    "screener_breakout", "screener_trend_follow", "screener_bottom_reversal",
    "screener_oversold_bounce", "screener_momentum_mid", "industry",
]
LABEL = {
    "morning": "早盘宝", "tail": "尾盘宝", "microdragon": "微龙战法",
    "screener_value_pick": "价值精选", "screener_quality_growth": "质优成长",
    "screener_pullback": "回踩低吸", "screener_breakout": "强势突破",
    "screener_trend_follow": "趋势跟随", "screener_bottom_reversal": "底部反转",
    "screener_oversold_bounce": "超跌反弹", "screener_momentum_mid": "中期动量",
    "industry": "行业精选",
}


def _rows(limit_days: int) -> list[tuple]:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        # ⚠️ 必须只取「已有 pct_5d 的交易日」：最新几个 trade_date 的 pct_5d 还没回填（5 日窗口），
        #    直接取 DISTINCT trade_date 会得到全是 NULL 的日期 ⇒ 胜率恒「无考察日」（2026-11-26 修）。
        dates = [r[0] for r in con.execute(
            "SELECT DISTINCT trade_date FROM strategy_evolution WHERE pct_5d IS NOT NULL "
            "ORDER BY trade_date DESC LIMIT ?", (limit_days,)).fetchall()]
        out = []
        for d in dates:
            for st, n, n5, w5 in con.execute(
                "SELECT strategy_type, COUNT(*), "
                "SUM(CASE WHEN pct_5d IS NOT NULL THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN pct_5d>0 THEN 1 ELSE 0 END) "
                "FROM strategy_evolution WHERE trade_date=? AND pct_5d IS NOT NULL "
                "GROUP BY strategy_type", (d,)).fetchall():
                out.append((d, st, n, n5 or 0, w5 or 0))
        return out
    finally:
        con.close()


def check(days: int, threshold: float, min_samples: int) -> dict:
    rows = _rows(days)
    by_date: dict[str, dict[str, tuple[int, int]]] = {}
    for d, st, n, n5, w5 in rows:
        if n5 >= min_samples:
            by_date.setdefault(d, {})[st] = (n5, w5)
    dates = sorted(by_date.keys())[-days:]

    alerts, healthy = [], []
    for st in WATCHED:
        series = []
        for d in dates:
            hit = by_date.get(d, {}).get(st)
            if hit:
                n5, w5 = hit
                series.append((d, round(w5 / n5 * 100, 1), n5))
        if len(series) < days:          # 数据不足 N 日 ⇒ 不下结论
            continue
        if all(wr < threshold for _, wr, _ in series):
            alerts.append({"strategy": st, "label": LABEL.get(st, st),
                           "series": series, "worst": min(s[1] for s in series)})
        else:
            healthy.append({"strategy": st, "label": LABEL.get(st, st),
                            "latest": series[-1][1]})
    return {"dates": dates, "threshold": threshold, "days": days,
            "alerts": alerts, "healthy": healthy}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--threshold", type=float, default=15.0)
    ap.add_argument("--min-samples", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = check(args.days, args.threshold, args.min_samples)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if res["alerts"] else 0

    print(f"【策略失效警戒】判据：连续 {args.days} 个交易日 5 日胜率 < {args.threshold:.0f}%"
          f"（每日样本 ≥ {args.min_samples}）")
    print(f"  考察日：{', '.join(res['dates']) or '无'}")
    if not res["alerts"]:
        print("  ✅ 无警戒（所有对照组近期胜率至少有一日达标）")
        return 0
    print(f"  ⚠️ {len(res['alerts'])} 个策略触发警戒：")
    for a in sorted(res["alerts"], key=lambda x: x["worst"]):
        detail = " / ".join(f"{d[5:]} {wr}%(n={n})" for d, wr, n in a["series"])
        print(f"    🔴 {a['label']}（{a['strategy']}）：{detail}")
    print("  ⇒ 对照组按 2026-10-28 口径不许停，只点名；请人判断是行情问题还是策略失效。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
