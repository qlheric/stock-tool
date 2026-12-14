# -*- coding: utf-8 -*-
"""回放 → 评估通道 CLI（E3 重定第 2 条 · 2026-09-26）。

用途：把回放样本的**评估读数**落成机读 JSON（`logs/replay_eval/replay_eval_<窗口end>.json`）；
读数件 `window.true_oos_split` / `window.caliber` 标明测试段是否真样本外。
判定逻辑全在 `app.services.replay_eval`（本文件只是入口，app 层不依赖 scripts 层）。

用法（后端 `.venv` 解释器）：
    backend\\.venv\\Scripts\\python.exe scripts\\replay_eval.py --run            # 真实跑一次（只读回放表）
    backend\\.venv\\Scripts\\python.exe scripts\\replay_eval.py --selftest       # 阴性/阳性对照
    backend\\.venv\\Scripts\\python.exe scripts\\replay_eval.py --run --days 90 --out-dir logs/replay_eval

⚠ 本脚本**只读**回放表、只写 `logs/replay_eval/`，不碰进化权重面、不改任何生产配置。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 本文件位于 backend/scripts/ ⇒ parents[1] 即 backend（`app` 包所在目录）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Windows 控制台默认 GBK：中文/符号直接 UnicodeEncodeError 崩栈（本仓库既有坑，照既有脚本做法强制 utf-8）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app.services.replay_eval as re_  # noqa: E402
import app.services.trading_style as ts  # noqa: E402

LINES = re_.LINES


# ─────────────────────────── 自检（阴性/阳性对照） ───────────────────────────
def _case(win_rate: float | None, payoff: float | None, er: float | None,
          n: int = 30) -> dict:
    """构造式回测结果：三段各一策略，分别落 short / mid / long 三线。

    三线各只放 1 个策略 ⇒ 线级数字可被引用（多策略会被判「不合并」，那是真实运行时的另一条路径）。
    """
    dates = [f"2026-08-{d:02d}" for d in range(1, 11)]      # 10 日 → 训练 7 / 测试 3
    train, test = re_.btf.split_dates(dates, re_.TEST_RATIO_DEFAULT)
    results = {}
    for stype in ("morning", "tail", "screener_value_pick"):  # → short / mid / long
        row = None if (n == 0 or win_rate is None) else {
            "n": n, "win_rate": win_rate, "payoff": payoff, "avg": er,
            "hit_rate": win_rate, "eval_field": "pct_x", "hit_threshold": 3.0,
        }
        train_row = None if row is None else dict(row)
        results[stype] = {
            "horizon": ts.horizon_of(stype),
            "train": train_row or {"n": 0, "win_rate": None, "payoff": None, "avg": None,
                                   "hit_rate": None, "eval_field": "pct_x", "hit_threshold": 3.0},
            "test": row or {"n": 0, "win_rate": None, "payoff": None, "avg": None,
                            "hit_rate": None, "eval_field": "pct_x", "hit_threshold": 3.0},
        }
    return {"dates": dates, "train_dates": train, "test_dates": test, "results": results}


# 三线闸门读数：显式给「与 LINE_TARGETS 相符」的值 ⇒ 红/绿**只由指标决定**，不因口径而红
# （判据纪律：阳性对照必须写明方向 —— 此处要让口径这一维**不成为红的来源**，否则红了也证明不了判据本身）
GATES_OK = {"short": "strict", "mid": None, "long": None}


def selftest() -> int:
    """阴性/阳性/零样本三组对照：红能红、绿能绿、零样本不编数。"""
    red = re_.judge_lines(_case(10.0, 0.50, -3.0), GATES_OK)
    green = re_.judge_lines(_case(60.0, 2.00, 1.50), GATES_OK)
    empty = re_.judge_lines(_case(None, None, None, n=0), GATES_OK)

    print("=" * 78)
    print("【阴性对照】三线均 win_rate=10.0 / 盈亏比=0.50 / E(R)=-3.0（闸门口径已对齐）")
    print("  期望：判据**能红**（整单未达标 ＋ 三线全否），且红因**指标**、非因口径")
    print("  实得：verdict=%s ｜ all_passed=%s" % (red["verdict"], red["all_passed"]))
    for ln in LINES:
        d = red["lines"][ln]
        print("        %-5s passed=%-5s gate_ok=%-5s %s"
              % (ln, d["passed"], d["gate_ok"], "；".join(d["fail_reasons"])))
    gate_ok_all = all(red["lines"][ln]["gate_ok"] for ln in LINES)
    print(f"  口径维是否全绿（红与口径无关的判据）：{gate_ok_all}")
    print("-" * 78)
    print("【阳性对照】三线均 win_rate=60.0 / 盈亏比=2.00 / E(R)=+1.5")
    print("  期望：判据**能绿**（防「判据恒红」）")
    print("  实得：verdict=%s ｜ all_passed=%s" % (green["verdict"], green["all_passed"]))
    for ln in LINES:
        print("        %-5s passed=%-5s" % (ln, green["lines"][ln]["passed"]))
    print("-" * 78)
    print("【零样本对照】三线 test 段 n=0（指标均为 None）")
    print("  期望：判未达标 ＋ 标记「样本不足」，**不把 None 当 0 值**")
    print(f"  实得：verdict={empty['verdict']}")
    for ln in LINES:
        s = empty["lines"][ln]["strategies"][0]
        print("        %-5s n=%s 指标=%s insufficient=%s %s"
              % (ln, s["n_test"], (s["win_rate"], s["payoff"], s["er"]),
                 s["insufficient"], "；".join(s["reasons"])))
    print("=" * 78)

    red_is_red = (
        red["verdict"] == "未达标" and not red["all_passed"]
        and all(not red["lines"][ln]["passed"] for ln in LINES)
        and gate_ok_all                                     # 红是「指标红」而非「口径红」
        and all(red["lines"][ln]["strategies"][0]["reasons"] for ln in LINES)
    )
    green_is_green = (green["verdict"] == "达标" and green["all_passed"]
                      and all(green["lines"][ln]["passed"] for ln in LINES))
    empty_is_empty = (
        empty["verdict"] == "未达标"
        and all(empty["lines"][ln]["strategies"][0]["insufficient"] for ln in LINES)
        and all(empty["lines"][ln]["strategies"][0]["win_rate"] is None for ln in LINES)
    )
    if red_is_red and green_is_green and empty_is_empty:
        print("自检结论：【通过】判据有效（红能红、绿能绿、零样本不编数；红因指标非因口径）")
        return 0
    if not red_is_red:
        print("自检结论：【不通过】判据无效 —— 阴性对照没红（只绿不红 = 判据无效）")
    if not green_is_green:
        print("自检结论：【不通过】判据无效 —— 阳性对照没绿（判据恒红）")
    if not empty_is_empty:
        print("自检结论：【不通过】零样本路径无效 —— 无样本时没有标记样本不足（或在编数）")
    return 1


# ─────────────────────────── 真实跑 ───────────────────────────
def run(days: int, test_ratio: float | None, out_dir: Path) -> int:
    reading = re_.run_eval(days=days, test_ratio=test_ratio, out_dir=out_dir)
    w = reading["window"]
    print("窗口：%s ~ %s（%s 天，end 取自 %s）"
          % (w["start"], w["end"], w.get("days"), w.get("end_source", "-")))
    print(f"样本外测试段（只评不调）：{w['test_dates']}")
    print("判据版本：%s ｜ 判定：%s"
          % (reading["criteria_version"], reading["verdict"]))
    if reading.get("unregistered_strategy_types"):
        print("⚠ 未在 STRATEGY_HORIZON 注册、被回退为 mid 的策略名：%s"
              % reading["unregistered_strategy_types"])
    for ln in LINES:
        d = reading["lines"][ln]
        agg = d.get("aggregate")
        print("  %-5s %s n_test=%s 胜率=%s 盈亏比=%s E(R)=%s 窗口=%s gate=%s/%s"
              % (ln, "达标  " if d["passed"] else "未达标", d["n_test_total"],
                 (agg or {}).get("win_rate"), (agg or {}).get("payoff"), (agg or {}).get("er"),
                 d["eval_fields"], d["gate_actual"], d["gate_required"]))
        for s in d["strategies"]:
            print("        └ %-22s n=%s 胜率=%s 盈亏比=%s E(R)=%s %s"
                  % (s["strategy_type"], s["n_test"], s["win_rate"], s["payoff"], s["er"],
                     "达标" if s["passed"] else "未达标：" + "；".join(s["reasons"])))
    print(f"机读读数：{reading['reading_path']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="回放→评估通道（E3 重定第 2 条）")
    ap.add_argument("--run", action="store_true", help="真实跑一次（默认动作）")
    ap.add_argument("--days", type=int, default=re_.DEFAULT_DAYS, help="评估窗口长度（自然日）")
    ap.add_argument("--test-ratio", type=float, default=None, help="样本外占比（默认取 split_dates 默认值）")
    ap.add_argument("--out-dir", default=str(re_.DEFAULT_OUT_DIR), help="机读读数落点")
    ap.add_argument("--selftest", action="store_true", help="阴性/阳性/零样本对照自检")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    return run(args.days, args.test_ratio, Path(args.out_dir))


if __name__ == "__main__":
    sys.exit(main())
