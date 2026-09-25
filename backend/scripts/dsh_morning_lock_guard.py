# -*- coding: utf-8 -*-
"""早盘宝产物守护（临时兜底 · 只读 + 告警，不改任何生产逻辑）

为什么存在：2026-09-24 早盘宝因外部源全灭而整天消失，**全程零告警**（同族第 4 例）。
本脚本是**在 Claude 那张正式单（`20260924-0950`）落地之前的过渡护栏**：
让「今天没生成早盘宝」这件事在**定时任务台账上可见**，而不是等老大来问。

判据：
  · 非交易日            → 静默 exit 0
  · 锁定文件存在        → 静默 exit 0
  · 交易日 + 文件缺失   → 打印 ERROR、尝试推送、**exit 2**（定时任务台账会记为失败）

用法（command 任务）：python -X utf8 scripts/dsh_morning_lock_guard.py
"""
import datetime as dt
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

DATA_DIR = os.path.join(os.path.dirname(BACKEND), "data")
today = dt.date.today().isoformat()
lock = os.path.join(DATA_DIR, "morning", "morning_{}.json".format(today))

# 非交易日判定（优先用项目自带日历；取不到就退回「周末即非交易日」）
is_td = None
try:
    from app.utils.trade_calendar import is_trade_day  # type: ignore
    is_td = bool(is_trade_day(today))
except Exception as e:  # noqa: BLE001
    wd = dt.date.today().weekday()
    is_td = wd < 5
    print("[guard] 交易日历不可用（{}），退回周末判定 ⇒ is_trade_day={}".format(str(e)[:60], is_td))

if not is_td:
    print("[guard] {} 非交易日 ⇒ 不检查早盘宝".format(today))
    sys.exit(0)

if os.path.exists(lock):
    sz = os.path.getsize(lock)
    print("[guard] ✅ {} 早盘宝已生成（{} B）".format(today, sz))
    sys.exit(0)

msg = ("🔴 早盘宝未生成：{}（锁定文件不存在 {}）\n"
       "可能原因：竞价快照源失败 / 系统代理不可用 / 09:25-09:45 窗口内进程未运行。\n"
       "请立刻查：logs/data-{}.log 中 09:2x 的「早盘宝竞价选股」与 spot_adapter 告警。"
       ).format(today, lock, today.replace("-", ""))
print("[guard] " + msg)

# 尽力推送（推不到也不影响 exit 2 的可见性）
try:
    from app.core.push import push_message  # type: ignore
    r = push_message("早盘宝未生成告警", msg)
    print("[guard] 推送返回: {}".format(r))
except Exception as e:  # noqa: BLE001
    print("[guard] 推送不可用（{}）—— 以退出码 2 让台账可见".format(str(e)[:80]))

sys.exit(2)
