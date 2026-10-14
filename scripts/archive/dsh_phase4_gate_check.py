# -*- coding: utf-8 -*-
"""D1 Phase 4 门槛自检（只读 · 纯本地 · 零额度）

背景（2026-09-26 DSH 亲测）：`_DUE_ITEMS` 里 D1 的文案写着「每轮进化后自检」，
但全仓**没有这段代码** —— 门槛是否已破只能靠人工通报（Claude 任务 11，末次 9-04=18）。
本脚本把该自检落成**可机读入口**：每日进化链跑完后执行一次，破门槛时落一份呈报件
进 `00-Inbox/AI-Suggestions/`，从而被「收件巡检通道」必然扫到。

口径裁定（DSH 2026-09-26）：
  **口径 B = 只统计 PARAM_GRID 里真正有参可调的策略**（无 PARAM_GRID 的策略没有参数可进化，
  把它们算进门槛只会制造假破）。口径 A（全部 strategy_type）仅作旁证一并打印。

样本面 = `strategy_evolution`（实盘样本），板块经 `stock_board` 映射（同 master_strategy_service._board_of）。
「已回填」= `pct_3d IS NOT NULL`。

退出码语义：**成功执行恒返回 0**（哪怕门槛未破 / 读不到库），异常信号只由输出与报告承载 ——
挂定时任务时，「门槛未破」不是失败。
"""
import datetime as dt
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

# 中文 Windows 默认控制台是 GBK，而 GBK **不含** `⇒`(U+21D2)：不重配 stdout 时本脚本
# 会在 L84「判据（口径B）…⇒ 门槛…」处 UnicodeEncodeError 崩栈 —— 崩点**恰在落呈报件
# （L88-113）之前** ⇒ **门槛真破时也不会落件**，收件巡检通道扫不到 = 静默失效。
# 同族：AGENTS.md v1.8.76 / 派单 `20260926-1310` §一.3。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
LOG_DIR = Path(r"G:\workagent1\stock-tool\logs")
STATE = LOG_DIR / "phase4_gate_state.json"
INBOX = Path(r"G:\Obsidian\AI_Project_Memory\00-Inbox\AI-Suggestions")
THRESHOLD = 30
GRID = ("screener_oversold_bounce", "screener_bottom_reversal",
        "screener_pullback", "screener_momentum_mid")

def main() -> int:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print("D1 Phase4 门槛自检 · 采集刻", now)
    if not DB.exists():
        print("  读不到库:", DB, "（不判失败，交人工核）")
        return 0
    con = sqlite3.connect("file:%s?mode=ro" % DB.as_posix(), uri=True)
    bmap = {r[0]: r[1] for r in con.execute("SELECT symbol, board FROM stock_board")}

    def bof(ts):
        return bmap.get((ts or "").split(".")[0], "未分类")

    def measure(only_grid: bool):
        rows, filled = Counter(), Counter()
        for ts, st, p3 in con.execute(
            "SELECT ts_code, strategy_type, pct_3d FROM strategy_evolution"
        ):
            if only_grid and st not in GRID:
                continue
            k = (bof(ts), st)
            rows[k] += 1
            if p3 is not None:
                filled[k] += 1
        return rows, filled

    out = {"checkedAt": now, "threshold": THRESHOLD, "verdict": {}, "top": {}}
    for label, only_grid in (("B_grid_strategies", True), ("A_all_strategy_types", False)):
        rows, filled = measure(only_grid)
        top = sorted(rows.items(), key=lambda kv: -kv[1])[:5]
        broke = [(list(k), v) for k, v in rows.items() if v >= THRESHOLD]
        out["verdict"][label] = {"groups": len(rows), "rows": sum(rows.values()),
                                 "max_rows": max(rows.values()) if rows else 0,
                                 "max_filled": max(filled.values()) if filled else 0,
                                 "ge_threshold": len(broke)}
        out["top"][label] = [{"board": k[0], "strategy": k[1], "rows": v,
                              "filled": filled[k]} for k, v in top]
        print("  [%s] 组数=%d 总行=%d 最大组=%d(已回填%d) >=%d 组数=%d" % (
            "口径B 仅PARAM_GRID" if only_grid else "口径A 全部策略类型",
            len(rows), sum(rows.values()),
            out["verdict"][label]["max_rows"], out["verdict"][label]["max_filled"],
            THRESHOLD, len(broke)))
        for k, v in top:
            print("      %-16s %-26s 行=%-4d 已回填=%d" % (k[0], k[1], v, filled[k]))

    vB = out["verdict"]["B_grid_strategies"]
    broken = vB["ge_threshold"] > 0
    out["gateBroken"] = broken
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("  状态落盘:", STATE)
    print("  判据（口径B）: 最大组 %d/%d，>=%d 组数 %d ⇒ 门槛%s" % (
        vB["max_rows"], THRESHOLD, THRESHOLD, vB["ge_threshold"],
        "**已破 · 应激活 Phase 4**" if broken else "未破（继续等）"))

    if broken:
        day = dt.date.today().isoformat()
        f = INBOX / ("%s-D1-Phase4门槛已破-dsh.md" % day)
        lines = [
            "---",
            "date: %s" % now,
            "from: DSH（自动自检 dsh_phase4_gate_check.py）",
            "to: 老大 / DSH",
            "type: 呈报（门槛触发 · 自动生成）",
            "status: pending",
            "---", "",
            "# D1 Phase 4 门槛已破 —— 请收口激活", "",
            "> 自检刻 `%s`｜判据口径 B（仅 PARAM_GRID 可调参策略）｜阈值 `%d`" % (now, THRESHOLD), "",
            "## 破门槛的 (板块×策略) 组", "",
            "| 板块 | 策略 | 行 | 已回填 |", "|:--|:--|--:|--:|",
        ]
        for (b, st), n in sorted(rows.items(), key=lambda kv: -kv[1]):
            if n >= THRESHOLD and st in GRID:
                lines.append("| %s | %s | %d | %d |" % (b, st, n, filled[(b, st)]))
        lines += ["", "## 【待拍板】Phase 4 是否就此激活（按板块回放参数进化）", "",
                  "- **【硬前置】激活前必须确认 `未分类` 两侧已收口**："
                  "参数侧 `strategy_evolve_params.py:463` 已剔，"
                  "技能/权重侧 `evolution_service.py:1029` 须同样剔。",
                  "  两侧口径相反时，同一批无板块归属（含空 ts_code）的个股会在两条通道拿到不同加成，"
                  "而**盘上无读数提示**（派单 `20260926-1310` §一.2）。",
                  "- 若激活：需 `strategy_evolve_params.evolve_parameters()` 具备 board 维度与回退链（见 briefs/b18 §Phase 4），",
                  "  落地状态由 DSH 核；激活后权重/参数按 (env,board,stype) 下发。",
                  "- 代价：一轮板块级 Optuna 回放（本地算力，零 API 额度）。",
                  "- 错了会怎样：板块组样本刚过 30 即激活 ⇒ 参数可能过拟合小样本（`宁缺毋滥`）；故激活前须先看该组**已回填**样本量与样本外表现。", ""]
        f.write_text("\n".join(lines), encoding="utf-8")
        print("  ⇒ 已落呈报件:", f)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
