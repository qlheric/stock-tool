# -*- coding: utf-8 -*-
"""回放 + 回测试跑脚本（任务12，2026-09-01）。

流程：create_all 建表 → 历史回放 → 回填 1/3/5 日表现 → 回测评估报告（切分口径见报告标题）。

用法（只在隔离测试库跑，绝不指向生产库）：
    DATABASE_URL=sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db SCHEDULER_ENABLED=false \
    .venv/Scripts/python.exe scripts/replay_backtest.py --start 2026-08-17 --end 2026-08-28
"""
import argparse

from app import models  # noqa: F401  注册全部 ORM 模型（含 strategy_evolution_replay）
from app.core.database import Base, engine
from app.services.backtest_framework import render_report, run_backtest
from app.services.replay_service import backfill_replay, run_replay


def main() -> None:
    ap = argparse.ArgumentParser(description="回放 + 回测试跑")
    ap.add_argument("--start", required=True, help="回放起始日 YYYY-MM-DD")
    ap.add_argument("--end", required=True, help="回放结束日 YYYY-MM-DD")
    ap.add_argument("--test-ratio", type=float, default=0.3, help="测试段（留出）占比")
    ap.add_argument("--no-replay", action="store_true", help="跳过回放，只回填+回测（已有样本时）")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)

    if not args.no_replay:
        print(f"[回放] {args.start} ~ {args.end} ...")
        r = run_replay(args.start, args.end)
        print("[回放结果]", r)
    else:
        print("[回放] 已跳过")

    filled = backfill_replay()
    print("[回填]", filled, "条")

    bt = run_backtest(args.start, args.end, test_ratio=args.test_ratio)
    print(render_report(bt))


if __name__ == "__main__":
    main()
