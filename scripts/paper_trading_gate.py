# -*- coding: utf-8 -*-
"""模拟盘准入判据（E3 阶段2 · A1）—— 纯本地脚本，**不连任何数据库**。

职责：读「样本外回测结果」JSON → 逐线判定 → 落 `logs/paper_trading_gate.json`（机读）
      ＋ 未达标时落一份呈报件到 `00-Inbox/AI-Suggestions/`。

🔴 本脚本**不自造任何阈值**，判据全部复用现有代码常量（出处随输出一并落盘，见 `thresholds`）：
  - 三线目标（胜率 / 盈亏比 / E(R)） ← `app.services.trading_style`
  - 分线持有天数与止损              ← `app.services.three_piece_config`
  - 样本外切分口径（后 30% 为测试段） ← `app.services.backtest_framework.split_dates`

线达标规则（**保守归并，不做任何跨策略加权估算**）：
  线达标 ⇔ 该线在样本外**至少有一个策略**，且其名下**全部**策略三条件全过，且闸门口径与
  `LINE_TARGETS[line]['gate']` 相符，且样本外窗口与 `split_dates` 口径一致。

输入 JSON 形状 = `backtest_framework.run_backtest()` 的返回值（含 dates / train_dates /
test_dates / results）。生产该文件的一条命令见交付报告「复核方式」。

用法：
    python scripts/paper_trading_gate.py --input logs/paper_trading_gate_input.json
    python scripts/paper_trading_gate.py --selftest      # 阴性对照：断言判据能红
"""
from __future__ import annotations

import argparse
import inspect
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Windows 控制台默认 GBK，中文/符号会炸 → 强制 utf-8（沿用本仓库既有脚本做法）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import app.services.backtest_framework as btf  # noqa: E402
import app.services.three_piece_config as tpc  # noqa: E402
import app.services.trading_style as ts  # noqa: E402

LINES = ("short", "mid", "long")
DEFAULT_INPUT = ROOT / "logs" / "paper_trading_gate_input.json"
DEFAULT_OUTPUT = ROOT / "logs" / "paper_trading_gate.json"
DEFAULT_REPORT_DIR = Path(r"G:\Obsidian\AI_Project_Memory\00-Inbox\AI-Suggestions")

# 样本外切分比例：直接读 split_dates 的默认参数，不手抄常量
TEST_RATIO = float(inspect.signature(btf.split_dates).parameters["test_ratio"].default)


def _module_const_loc(module: ModuleType, name: str) -> str:
    """常量出处（`文件:行号`）—— 直读源文件逐行扫，不靠手抄（防行号漂移）。

    注意：**不能用** `inspect.getsourcelines(module)` 的起始行做基准 —— 实测它对模块
    返回的行号比真实位置**小 1**（本次踩到，故改为直读文件、enumerate 从 1 起）。
    """
    try:
        path = inspect.getsourcefile(module)
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError):  # 源码取不到（如已编译分发）
        return "未找到"
    for i, ln in enumerate(text.splitlines(), start=1):
        head = ln.lstrip()
        if head.startswith(name + " =") or head.startswith(name + ":"):
            return "%s:%d" % (path, i)
    return "未找到"


def _func_loc(func) -> str:
    """函数定义出处（`文件:行号`）。"""
    try:
        return "%s:%d" % (inspect.getsourcefile(func), inspect.getsourcelines(func)[1])
    except (OSError, TypeError):
        return "未找到"


def thresholds_doc() -> dict:
    """判据用到的全部常量：值 + 出处（机读，供复核逐字核对）。"""
    return {
        "LINE_TARGETS": {"loc": _module_const_loc(ts, "LINE_TARGETS"), "value": ts.LINE_TARGETS},
        "ER_TARGET": {"loc": _module_const_loc(ts, "ER_TARGET"), "value": ts.ER_TARGET},
        "CRITERIA_VERSION": {"loc": _module_const_loc(ts, "CRITERIA_VERSION"),
                             "value": ts.CRITERIA_VERSION},
        "HOLD_DAYS": {"loc": _module_const_loc(tpc, "HOLD_DAYS"), "value": tpc.HOLD_DAYS},
        "STOP_PCT": {"loc": _module_const_loc(tpc, "STOP_PCT"), "value": tpc.STOP_PCT},
        "HORIZON_TO_LINE": {"loc": _module_const_loc(tpc, "HORIZON_TO_LINE"),
                            "value": tpc.HORIZON_TO_LINE},
        "split_dates_test_ratio": {"loc": _func_loc(btf.split_dates), "value": TEST_RATIO},
    }


def judge(payload: dict) -> dict:
    """按三线达标口径逐线判定。纯函数：不读盘、不写盘、不连库。"""
    dates = list(payload.get("dates") or [])
    train_decl = list(payload.get("train_dates") or [])
    test_decl = list(payload.get("test_dates") or [])
    declared_gate = payload.get("gate")

    # ── 硬约束 3：样本外窗口必须与回测框架切分口径一致 ──
    caliber = {
        "source": _func_loc(btf.split_dates),
        "test_ratio": TEST_RATIO,
        "declared_test_dates": test_decl,
        "caliber_match": False,
        "note": "",
    }
    if not dates:
        caliber["note"] = "输入未带 dates，无法核对切分口径 → 整单判为未达标"
    else:
        tr, te = btf.split_dates(dates, TEST_RATIO)
        caliber["expected_test_dates"] = te
        caliber["caliber_match"] = (tr == train_decl and te == test_decl)
        if not caliber["caliber_match"]:
            caliber["note"] = "输入窗口与 split_dates 口径不一致 → 整单判为未达标"
    caliber_ok = bool(caliber["caliber_match"])

    # ── 策略 → 线（复用 three_piece_config.HORIZON_TO_LINE）──
    per_line: dict[str, list] = {ln: [] for ln in LINES}
    unknown: list[str] = []
    for stype, rec in sorted((payload.get("results") or {}).items()):
        line = tpc.HORIZON_TO_LINE.get(ts.horizon_of(stype))
        if line not in per_line:
            unknown.append(stype)
            continue
        per_line[line].append((stype, rec))

    lines_out: dict[str, dict] = {}
    for line in LINES:
        target = ts.LINE_TARGETS[line]
        need_gate = target.get("gate")
        gate_ok = (need_gate is None) or (declared_gate == need_gate)

        strat_rows = []
        for stype, rec in per_line[line]:
            test = (rec or {}).get("test") or {}
            ev = ts.evaluate_line(line, test.get("win_rate"), test.get("payoff"), test.get("avg"))
            reasons = []
            if not test.get("n"):      # 样本外零样本：与「指标不达标」区别开，免得误读成 0 值
                reasons.append("样本外无样本（n=%s）" % test.get("n"))
            else:
                if not ev["win_rate_ok"] and ev["win_rate_required"]:
                    reasons.append("胜率 %s 未达 %s%%" % (test.get("win_rate"), ev["win_rate_target"]))
                if not ev["payoff_ok"]:
                    reasons.append("盈亏比 %s 未达 >%s" % (test.get("payoff"), ev["payoff_target"]))
                if not ev["er_ok"]:
                    reasons.append("E(R) %s 未达 >%s" % (test.get("avg"), ev["er_target"]))
            strat_rows.append({
                "strategy_type": stype,
                "horizon": ts.horizon_of(stype),
                "n": test.get("n"),
                "win_rate": test.get("win_rate"),
                "payoff": test.get("payoff"),
                "er": test.get("avg"),
                "criteria": ev["criteria"],
                "passed": ev["all_passed"],
                "reasons": reasons or ([] if ev["all_passed"] else ["样本缺失"]),
            })

        line_pass = bool(strat_rows) and all(s["passed"] for s in strat_rows) and gate_ok and caliber_ok
        fail_reasons = []
        if not strat_rows:
            fail_reasons.append("样本外无该线策略数据")
        if not gate_ok:
            fail_reasons.append("闸门口径不符：该线要求 gate=%s，输入声明 gate=%s"
                                % (need_gate, declared_gate))
        if not caliber_ok:
            fail_reasons.append("样本外窗口口径不一致")
        for s in strat_rows:
            if not s["passed"]:
                fail_reasons.append("%s：%s" % (s["strategy_type"], "；".join(s["reasons"])))

        lines_out[line] = {
            "line": line,
            "criteria": target.get("criteria"),
            "gate_required": need_gate,
            "hold_days": tpc.HOLD_DAYS.get(line),
            "stop_pct": tpc.STOP_PCT.get(line),
            "strategies": strat_rows,
            "passed": line_pass,
            "fail_reasons": fail_reasons,
        }

    all_passed = all(v["passed"] for v in lines_out.values())
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "criteria_version": ts.CRITERIA_VERSION,
        "caliber": caliber,
        "thresholds": thresholds_doc(),
        "unknown_strategy_types": unknown,
        "lines": lines_out,
        "all_passed": all_passed,
        "verdict": "达标" if all_passed else "未达标",
    }


def render_report(verdict: dict) -> str:
    """未达标呈报件（中文串一律用「」，不用 ASCII 双引号）。"""
    lines = [
        "---",
        "date: %s" % datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
        "from: Claude Code",
        "type: 呈报",
        "to: DSH",
        "tags: [模拟盘, 准入判据, 未达标]",
        "---",
        "",
        "# 模拟盘准入判据 · 未达标呈报",
        "",
        "判据版本：%s ｜ 判定：**%s**" % (verdict["criteria_version"], verdict["verdict"]),
        "",
        "## 一、样本外窗口口径",
        "",
        "- 出处：`%s`（`test_ratio` 默认 %s）" % (verdict["caliber"]["source"], verdict["caliber"]["test_ratio"]),
        "- 实际测试段：%s ~ %s" % (
            verdict["caliber"]["declared_test_dates"][0] if verdict["caliber"]["declared_test_dates"] else "—",
            verdict["caliber"]["declared_test_dates"][-1] if verdict["caliber"]["declared_test_dates"] else "—"),
        "- 与框架口径一致：%s" % verdict["caliber"]["caliber_match"],
        "",
        "## 二、逐线判定",
        "",
        "| 线 | 判据 | 结论 | 未过原因 |",
        "|---|---|---|---|",
    ]
    for line in LINES:
        v = verdict["lines"][line]
        lines.append("| %s | %s | %s | %s |" % (
            line, v["criteria"], "达标" if v["passed"] else "**未达标**",
            "；".join(v["fail_reasons"]) or "—"))
    lines += ["", "## 三、逐策略读数（样本外 test 段）", "",
              "| 线 | 策略 | 样本数 | 胜率 | 盈亏比 | E(R) | 结论 |", "|---|---|---|---|---|---|---|"]
    for line in LINES:
        for s in verdict["lines"][line]["strategies"]:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                line, s["strategy_type"], s["n"], s["win_rate"], s["payoff"], s["er"],
                "达标" if s["passed"] else "未达标"))
    lines += ["", "## 四、阈值出处（机读副本见 `logs/paper_trading_gate.json`）", ""]
    for k, v in verdict["thresholds"].items():
        lines.append("- `%s` = `%s`  ← `%s`" % (k, json.dumps(v["value"], ensure_ascii=False), v["loc"]))
    lines += ["", "> 本件由 `scripts/paper_trading_gate.py` 自动生成，仅供复核，不改任何生产配置。", ""]
    return "\n".join(lines)


def run(input_path: Path, output_path: Path, report_dir: Path,
        write_report: bool = True) -> dict:
    """跑一次判定并落盘。input/output/report_dir 全显式传入（自检走临时目录）。"""
    payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
    verdict = judge(payload)
    verdict["input_path"] = str(input_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(verdict, ensure_ascii=False, indent=2), encoding="utf-8")

    verdict["report_path"] = None
    if write_report and not verdict["all_passed"]:
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M")
        rp = Path(report_dir) / ("%s-e3-paper-trading-gate-未达标-claude.md" % stamp)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(render_report(verdict), encoding="utf-8")
        verdict["report_path"] = str(rp)
    return verdict


# ─────────────────────────── 阴性对照（自检） ───────────────────────────
def _case(payload_gate: str, wr: float, payoff: float, er: float) -> dict:
    """构造式样本：日期表按 split_dates 口径自洽，红/绿只由指标决定。"""
    dates = ["2026-08-%02d" % d for d in range(1, 11)]  # 10 日 → 训练 7 / 测试 3
    train, test = btf.split_dates(dates, TEST_RATIO)
    results = {}
    for stype in ("morning", "tail", "screener_value_pick"):  # 分别落 short / mid / long 三线
        metrics = {"n": 30, "win_rate": wr, "payoff": payoff, "avg": er,
                   "hit_rate": wr, "eval_field": "pct", "hit_threshold": 0.0}
        results[stype] = {"horizon": ts.horizon_of(stype), "train": dict(metrics),
                          "test": dict(metrics)}
    return {"dates": dates, "train_dates": train, "test_dates": test,
            "gate": payload_gate, "results": results}


def selftest() -> int:
    """造必然不达标的输入，断言判据能红；再跑一组必然达标，证明判据不是恒红。"""
    tmp = Path(tempfile.mkdtemp(prefix="ptg_selftest_"))
    try:
        red_in = tmp / "red_input.json"
        red_in.write_text(json.dumps(_case("strict", 10.0, 0.50, -3.0), ensure_ascii=False),
                          encoding="utf-8")
        green_in = tmp / "green_input.json"
        green_in.write_text(json.dumps(_case("strict", 60.0, 2.00, 1.50), ensure_ascii=False),
                            encoding="utf-8")

        red = run(red_in, tmp / "red_out.json", tmp)
        green = run(green_in, tmp / "green_out.json", tmp)

        print("=" * 78)
        print("【阴性对照 · 构造式】输入：三线均 win_rate=10.0 / payoff=0.50 / E(R)=-3.0")
        print("  期望：判据**能红**（整单未达标 + 三线全否）")
        print("  实得：verdict=%s ｜ all_passed=%s ｜ 口径一致=%s"
              % (red["verdict"], red["all_passed"], red["caliber"]["caliber_match"]))
        for line in LINES:
            print("        %-5s passed=%-5s %s"
                  % (line, red["lines"][line]["passed"],
                     "；".join(red["lines"][line]["fail_reasons"])))
        print("  呈报件：%s" % (Path(red["report_path"]).name if red["report_path"] else "未落（异常）"))
        print("-" * 78)
        print("【阳性对照 · 构造式】输入：三线均 win_rate=60.0 / payoff=2.00 / E(R)=+1.5")
        print("  期望：判据**能绿**")
        print("  实得：verdict=%s ｜ all_passed=%s ｜ 口径一致=%s"
              % (green["verdict"], green["all_passed"], green["caliber"]["caliber_match"]))
        for line in LINES:
            print("        %-5s passed=%-5s" % (line, green["lines"][line]["passed"]))
        print("=" * 78)

        red_is_red = (red["verdict"] == "未达标"
                      and not red["all_passed"]
                      and all(not red["lines"][ln]["passed"] for ln in LINES)
                      and red["caliber"]["caliber_match"] is True   # 红是「指标红」而非「口径红」
                      and red["report_path"] is not None)
        green_is_green = (green["verdict"] == "达标" and green["all_passed"]
                          and all(green["lines"][ln]["passed"] for ln in LINES)
                          and green["report_path"] is None)
        if red_is_red and green_is_green:
            print("自检结论：【通过】判据有效（红能红、绿能绿；红因指标、非因口径）")
            return 0
        if not red_is_red:
            print("自检结论：【不通过】判据无效 —— 阴性对照没有红（只绿不红 = 判据无效）")
        if not green_is_green:
            print("自检结论：【不通过】判据无效 —— 阳性对照没有绿（判据恒红）")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)  # 隔离临时目录，跑完即删


def main() -> int:
    ap = argparse.ArgumentParser(description="模拟盘准入判据（E3 阶段2 · A1）")
    ap.add_argument("--input", default=str(DEFAULT_INPUT), help="样本外回测结果 JSON")
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT), help="机读判定结果落点")
    ap.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR), help="未达标呈报件落点")
    ap.add_argument("--no-report", action="store_true", help="只出 JSON，不落呈报件")
    ap.add_argument("--selftest", action="store_true", help="阴性对照自检（构造式，跑完即删）")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not Path(args.input).exists():
        print("输入不存在：%s" % args.input)
        print("先用回测框架产出（示例命令见交付报告「复核方式」第 2 条）。")
        return 2
    v = run(Path(args.input), Path(args.output), Path(args.report_dir),
            write_report=not args.no_report)
    print("判定：%s ｜ 口径一致：%s ｜ 输入：%s"
          % (v["verdict"], v["caliber"]["caliber_match"], v["input_path"]))
    for line in LINES:
        d = v["lines"][line]
        print("  %-5s %s  n_strategies=%d  %s"
              % (line, "达标  " if d["passed"] else "未达标", len(d["strategies"]),
                 "；".join(d["fail_reasons"])))
    print("机读结果：%s" % args.output)
    if v["report_path"]:
        print("呈报件：%s" % v["report_path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
