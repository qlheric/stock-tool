# -*- coding: utf-8 -*-
"""判据 v2 回归自检（纯函数，不碰 DB）—— 2026-09-11 DSH 立

老大 2026-09-11 拍板「改判据不改策略」：短线线取消「胜率≥50%」门槛，改绑 strict 环境闸门。
本脚本锁死 v2 语义，任何人改动 `trading_style.LINE_TARGETS/evaluate_line` 后跑一次即可发现回归。

用法：cd G:\\workagent1\\stock-tool\\backend && .venv\\Scripts\\python.exe ..\\scripts\\dsh_criteria_v2_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.services.trading_style import CRITERIA_VERSION, LINE_TARGETS, evaluate_line  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'✅' if cond else '❌'} {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def main() -> int:
    print(f"判据版本 = {CRITERIA_VERSION}")
    print("\n[1] 短线：不设胜率门槛，总条件数 = 2")
    t = evaluate_line("short", 35.6, 1.85, 1.13)
    check("win_rate_required=False", t["win_rate_required"] is False)
    check("win_rate_target=None", t["win_rate_target"] is None)
    check("conditions_total=2", t["conditions_total"] == 2, str(t["conditions_total"]))
    check("win_rate_ok=None（剔除，不算未达标）", t["win_rate_ok"] is None)
    check("低胜率也能全过（盈亏比+E(R) 达标）", t["all_passed"] is True, f"passed={t['passed']}")
    check("gate=strict", t["gate"] == "strict", str(t["gate"]))

    print("\n[2] 短线：胜率高低不影响判定（原 v1 会因 35.6% 判 ❌）")
    lo = evaluate_line("short", 35.6, 1.85, 1.13)
    hi = evaluate_line("short", 58.6, 1.16, 1.107)   # 冰点收窄那档：高胜率但盈亏比掉线
    check("低胜率+好盈亏比 → 过", lo["all_passed"] is True)
    check("高胜率+差盈亏比 → 不过（正是 v2 要修的判据错误）", hi["all_passed"] is False,
          f"payoff_ok={hi['payoff_ok']}")

    print("\n[3] 波段/长线：维持 v1 三条件不变")
    for line, wr, pf, er in (("mid", 47.5, 1.78, 1.23), ("long", 43.0, 2.01, 1.33)):
        t = evaluate_line(line, wr, pf, er)
        check(f"{line}: win_rate_required=True", t["win_rate_required"] is True)
        check(f"{line}: conditions_total=3", t["conditions_total"] == 3)
        check(f"{line}: 达标案例 all_passed", t["all_passed"] is True, f"passed={t['passed']}")

    print("\n[4] 边界：None 一律按未达标（宁缺毋滥）")
    t = evaluate_line("short", None, None, None)
    check("short 全 None → 0/2 不过", t["passed"] == 0 and t["all_passed"] is False)
    t = evaluate_line("mid", None, 2.0, 1.0)
    check("mid 胜率 None → 未达标计入（1/3）", t["passed"] == 2 and t["all_passed"] is False,
          f"passed={t['passed']}")

    print("\n[5] 未知线回退波段口径（不静默放行）")
    t = evaluate_line("unknown_line", 50.0, 2.0, 1.0)
    check("回退 mid：需胜率 + 3 条件", t["win_rate_required"] is True and t["conditions_total"] == 3)

    print("\n[6] 配置一致性")
    check("LINE_TARGETS 三线齐备", set(LINE_TARGETS) == {"short", "mid", "long"})
    check("全部带 criteria 文案", all("criteria" in v for v in LINE_TARGETS.values()))
    check("盈亏比门槛统一 1.5", {v["payoff_target"] for v in LINE_TARGETS.values()} == {1.5})

    print(f"\n{'=' * 46}")
    if FAILS:
        print(f"❌ 回归失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("✅ 判据 v2 全部通过（6 组 / 18 项断言）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
