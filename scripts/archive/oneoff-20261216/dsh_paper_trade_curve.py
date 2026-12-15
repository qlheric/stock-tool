# -*- coding: utf-8 -*-
r"""模拟盘曲线日更（P2·人力可操作 ≤5 只 + 严格止损）—— 常驻运维脚本。

为什么要有它（2026-10-04 DSH 实测）：
  编排引擎 `backend/scripts/dsh_quant_paper_trade.py` 是**只读**件、只用 print 交结果
  ⇒ `equity_snapshot` 里那条 −119 的直线（`base_capital=0`、只反映 1 笔手工单）**不是资金曲线**，
  而 `sim_position`/`sim_trade` 各只有 1 笔手工单 ⇒ **模拟盘从未真正日更过**。
  本件不改引擎，只把它的每日结果**逐日落成曲线**（一行一 JSON），供人一眼看走势。

口径（与引擎一致，不另立一套）：
  - 标的：`strategy_evolution` 每日精选 top 5（有止损优先 + score 降序 + 去重）
  - 买入：选股日收盘价；卖出：持有期 low<=stop_price 即卖（min(open,stop) 保守成交）
  - 调仓：每 5 交易日；仓位：5 只等权（每只 20%）

行为：
  1) 起止：默认 `--from 2026-08-17`（引擎最早样本）到库内最新交易日；
  2) 以子进程跑引擎（`backend/.venv` 解释器、cwd=backend），**捕获 stdout**；
  3) 用**固定格式**正则解析摘要（解析失败 ⇒ 落日志 + 非零退出，**不许静默**）；
  4) `--dry` 只解析打印不落盘；否则**追加**一行 JSON 到
     `data/paper_trade/paper_trade_curve.jsonl`（同日重复 ⇒ 覆盖同日那行，幂等）；
  5) 先落盘、后打印（沿用 `v1.8.19②`）。

用法：
  backend\.venv\Scripts\python.exe -X utf8 scripts\dsh_paper_trade_curve.py --dry
  backend\.venv\Scripts\python.exe -X utf8 scripts\dsh_paper_trade_curve.py --run
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys

ST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # = stock-tool
ROOT = os.path.join(ST, "backend")                                          # = stock-tool/backend
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
ENGINE = os.path.join(ROOT, "scripts", "dsh_quant_paper_trade.py")
OUT = os.path.join(ST, "data", "paper_trade", "paper_trade_curve.jsonl")
LOG = os.path.join(ST, "logs", "paper_trade_curve.log")

RE_TOTAL = re.compile(r"总收益\s*(-?\d+(?:\.\d+)?)%")
RE_MDD = re.compile(r"最大回撤\s*(\d+(?:\.\d+)?)%")
RE_SHARPE = re.compile(r"夏普\s*(-?\d+(?:\.\d+)?)")
RE_BUY = re.compile(r"买入\s*(\d+)\s*笔")
RE_STOP = re.compile(r"止损触发\s*(\d+)\s*次")
RE_DAYS = re.compile(r"交易日\s*(\d+)\s*个")
RE_WINDOW = re.compile(r"·\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})\s*===")
RE_CASH = re.compile(r"现金\s*(\d+(?:\.\d+)?)")


def log(msg: str) -> None:
    line = "%s | %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def _is_trade_day() -> bool:
    """读后端的交易日历判今天（脚本侧再设一道闸 · 见 main 里的说明）。"""
    try:
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        from app.utils.trade_calendar import is_trade_day
        return bool(is_trade_day())
    except Exception as e:                                   # noqa: BLE001
        log("**交易日历不可用（%s）⇒ 保守跳过，不落点**" % str(e)[:80])
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只解析打印，不落盘")
    ap.add_argument("--run", action="store_true", help="真跑并落盘")
    a = ap.parse_args()
    if not (a.dry or a.run):
        ap.error("请显式给 --dry 或 --run")

    if not os.path.isfile(PY):
        log("**解释器不在** %s" % PY); return 2
    if not os.path.isfile(ENGINE):
        log("**引擎不在** %s" % ENGINE); return 2

    # ⚠️ 交易日闸（2026-10-05 实证补 · DSH）：
    #   任务排期是 `mon-fri`（按星期、不看日历），而**在跑的服务里可能仍是旧任务码**
    #   （2026-10-05 就是这么多落了一个假期重复点：闸 21:31 才提交、服务 14:46 已启动）。
    #   ⇒ 闸必须落在**本脚本**：任务每次都从盘上读它，故**立即生效、无需重启服务**。
    #   只拦 `--run`（写盘），`--dry` 保留可预演性。
    if a.run and not _is_trade_day():
        log("非交易日，跳过（不落点）")
        return 0

    r = subprocess.run([PY, "-X", "utf8", ENGINE], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    if r.returncode != 0:
        log("**引擎退出码 %d**（前 200 字）%s" % (r.returncode, out.strip()[:200])); return 3

    m_total = RE_TOTAL.search(out)
    m_mdd = RE_MDD.search(out)
    m_sharpe = RE_SHARPE.search(out)
    m_win = RE_WINDOW.search(out)
    if not (m_total and m_mdd and m_sharpe and m_win):
        log("**摘要解析失败（格式变了？）**原文前 300 字：%s" % out.strip()[:300]); return 4

    rec = {
        "as_of": dt.datetime.now().strftime("%Y-%m-%d"),
        "window_from": m_win.group(1),
        "window_to": m_win.group(2),
        "total_return_pct": float(m_total.group(1)),
        "max_drawdown_pct": float(m_mdd.group(1)),
        "sharpe": float(m_sharpe.group(1)),
        "trading_days": int(RE_DAYS.search(out).group(1)) if RE_DAYS.search(out) else None,
        "buys": int(RE_BUY.search(out).group(1)) if RE_BUY.search(out) else None,
        "stop_hits": int(RE_STOP.search(out).group(1)) if RE_STOP.search(out) else None,
        "cash": float(RE_CASH.search(out).group(1)) if RE_CASH.search(out) else None,
        "note": "只读引擎摘要曲线；非台账口径，台账见 equity_snapshot（当前仅反映手工单）",
    }

    if a.dry:
        log("dry：%s" % json.dumps(rec, ensure_ascii=False))
        return 0

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows = []
    if os.path.isfile(OUT):
        for line in io.open(OUT, encoding="utf-8", errors="replace").read().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    rows = [x for x in rows if x.get("as_of") != rec["as_of"]]
    rows.append(rec)
    rows.sort(key=lambda x: x.get("as_of") or "")
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    log("已落盘：%s（共 %d 点）｜%s" % (OUT, len(rows), json.dumps(rec, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
