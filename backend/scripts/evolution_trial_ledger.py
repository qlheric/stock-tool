# -*- coding: utf-8 -*-
"""进化试验台账 CLI ＋ 自检（E3 口径 v2 工程件 A · 派单 20260926-2220 §一.A.4）。

判定/组装逻辑全在 `app.services.evolution_trial_ledger`（本文件只是入口）。

用法（后端 `.venv` 解释器）：
    backend\\.venv\\Scripts\\python.exe scripts\\evolution_trial_ledger.py --selftest
    backend\\.venv\\Scripts\\python.exe scripts\\evolution_trial_ledger.py --show      # 读当日台账、打印摘要

⚠ 本脚本**只写** `logs/evolution_trials/`，不碰进化权重面、不改任何生产配置。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app.services.evolution_trial_ledger as L  # noqa: E402

REQUIRED_KEYS = ("round_no", "ts", "N", "n_caliber", "n_groups", "window", "grid",
                 "groups", "lines", "oos_caliber")


def _sample_round(round_no: int = 1) -> dict:
    """构造一轮**合成**台账（三线各一策略 ⇒ 线级数字可被引用）。"""
    window = {"start": "2026-09-12", "end": "2026-09-26",
              "n_dates": 10, "n_sections": 10, "n_rows": 4820}
    grid = {"screener_pullback": {"pullback_ma20.dist": [0.02, 0.03, 0.05]}}
    groups = [
        {"group": "screener_pullback", "strategy_type": "screener_pullback",
         "line": "mid", "method": "optuna", "n_trials": 23,
         "in_sample": {"n": 140, "win_rate": 54.3, "hit_rate": 31.4, "avg3": 1.12},
         "holdout_tail": {"n": 41, "win_rate": 51.2, "hit_rate": 29.3, "avg3": 0.94},
         "changed": True},
    ]
    lines = L.build_lines(groups, lambda st: "mid")
    return L.build_round_entry(round_no=round_no, window=window, grid=grid,
                               groups=groups, lines=lines)


def selftest() -> int:
    """阴性 ／ 阳性 ／ 能红 三组对照。"""
    bad: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        out = Path(td)

        # ── 绿屏：正常一轮 ⇒ 文件**真被写出**、字段齐、N 对得上
        entry = _sample_round(1)
        path = L.write_round(entry, out_dir=out)
        if not path.exists():
            bad.append("绿屏：台账文件未写出 %s" % path)
        else:
            doc = json.loads(path.read_text(encoding="utf-8"))
            miss = [k for k in REQUIRED_KEYS if k not in doc["rounds"][0]]
            if miss:
                bad.append("绿屏：轮记录缺字段 %s" % miss)
            if doc["rounds"][0]["N"] != 23:
                bad.append("绿屏：N 应为 23，实为 %r" % doc["rounds"][0]["N"])
            if doc["rounds"][0]["window"]["n_sections"] != 10:
                bad.append("绿屏：样本窗口截面数丢失")
            if "mid" not in doc["rounds"][0]["lines"]:
                bad.append("绿屏：各线样本外指标缺失")

        # ── 只加不改：同日第二轮必须**追加**，第一轮原样保留
        L.write_round(_sample_round(2), out_dir=out)
        doc = json.loads(path.read_text(encoding="utf-8"))
        if [r["round_no"] for r in doc["rounds"]] != [1, 2]:
            bad.append("只加不改：同日第二轮未追加（rounds=%s）"
                       % [r["round_no"] for r in doc["rounds"]])

        # ── 红屏（阴性对照）：N 缺失必须**报错**，不许静默补默认值
        try:
            L.build_round_entry(
                round_no=3,
                window={"start": "a", "end": "b", "n_dates": 1, "n_sections": 1, "n_rows": 1},
                grid={},
                groups=[{"group": "g", "strategy_type": "s", "n_trials": None}],
                lines={},
            )
            bad.append("红屏失败：n_trials=None 竟然通过了（台账治不了「从不报 N」）")
        except L.TrialLedgerError:
            print("[红屏] n_trials=None ⇒ TrialLedgerError ✅（能红）")

    if bad:
        print("[台账自检] ❌ 未通过 %d 项：" % len(bad))
        for b in bad:
            print("   -", b)
        return 1
    print("[台账自检] ✅ 全过：绿屏（落盘＋字段齐＋N 对账＋只加不改）／红屏（N 缺失能红）")
    return 0


def show() -> int:
    path = L.LEDGER_DIR / ("evolution_trials_%s.json" % __import__("datetime").date.today().isoformat())
    if not path.exists():
        print("当日台账不存在：%s" % path)
        return 1
    doc = json.loads(path.read_text(encoding="utf-8"))
    print("台账 %s（%d 轮）" % (path, len(doc["rounds"])))
    for r in doc["rounds"]:
        w = r["window"]
        print("  第 %s 轮 @ %s：N=%s（%s 组）窗口 %s~%s / %s 截面 / %s 行"
              % (r["round_no"], r["ts"], r["N"], r["n_groups"],
                 w["start"], w["end"], w["n_sections"], w["n_rows"]))
        for line, slot in r["lines"].items():
            print("    └ %-8s n=%s 胜率=%s 达标率=%s E(R)=%s"
                  % (line, slot.get("n"), slot.get("win_rate"),
                     slot.get("hit_rate"), slot.get("avg3")))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="进化试验台账（E3 口径 v2 工程件 A）")
    ap.add_argument("--selftest", action="store_true", help="绿/红两组对照自检")
    ap.add_argument("--show", action="store_true", help="打印当日台账摘要")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    return show()


if __name__ == "__main__":
    sys.exit(main())
