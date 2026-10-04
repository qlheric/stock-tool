# -*- coding: utf-8 -*-
"""模拟盘曲线日更任务（P2）—— 供 `scheduler.py` 注册。

为什么单开一个模块而不改 `jobs.py`（2026-10-04 DSH）：
  `jobs.py` 2128 行、被调度器整体 import；为一件新增任务去动它，改动面与回归面都太大。
  本模块只做一件事：调 `scripts/dsh_paper_trade_curve.py --run` 落一个曲线点。

任务契约（沿用 `jobs.py` 的既有约定）：
  - 无参函数；自己起子进程、自己捕异常，**绝不把异常抛给调度器**；
  - 失败只落日志（`logs/paper_trade_curve.log` 由脚本自己写，这里再落一条汇总）；
  - 幂等：脚本按 `as_of` 覆盖同日点，重复跑不会污染曲线。
"""
from __future__ import annotations

import os
import subprocess

from app.utils.trade_calendar import is_trade_day

ST = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # = stock-tool
PY = os.path.join(ST, "backend", ".venv", "Scripts", "python.exe")
SCRIPT = os.path.join(ST, "scripts", "dsh_paper_trade_curve.py")


def job_paper_trade_curve() -> None:
    """每个交易日 20:50：跑一次「≤5 只 + 严格止损」模拟盘并把结果落成曲线点。

    ⚠️ 排期用的是 `mon-fri`（按**星期**，不看交易日历）⇒ 长假里的工作日同样会被触发。
    故与 `jobs.job_emotion_daily` **同款**加一道 `is_trade_day()` 闸（该件 2026-10-04 确立的惯例）：
    非交易日直接记录并返回，**不追加曲线点** —— 否则假期会多出同一窗口的重复点。
    """
    try:
        if not is_trade_day():
            print("[paper_trade_curve] 今日非交易日，跳过（不追加曲线点）")
            return
        if not os.path.isfile(PY) or not os.path.isfile(SCRIPT):
            print("[paper_trade_curve] **缺件**：PY=%s SCRIPT=%s" % (PY, SCRIPT))
            return
        r = subprocess.run([PY, "-X", "utf8", SCRIPT, "--run"], cwd=ST, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3600)
        tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        print("[paper_trade_curve] rc=%d ｜ %s" % (r.returncode, (tail[-1] if tail else "")[:200]))
    except Exception as e:                     # noqa: BLE001 —— 任务内异常必须自己吞掉
        print("[paper_trade_curve] 异常：%s" % str(e)[:200])
