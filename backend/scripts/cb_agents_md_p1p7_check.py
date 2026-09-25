# -*- coding: utf-8 -*-
"""P1–P7 落规则层 · **只读核验器**（CB-Worker 重建版 v1 · 2026-09-23）

【为什么有这个文件】
原脚本 `_tmp_cb_1125_p1p7.py` 按当时纪律「临时脚本用后即删」被删、**且未归档**：
DSH `2026-09-23 21:12` 全盘搜 `p1p7|1125` **0 命中**，`_tmp_archive\\20260923` 的 27 件中亦无它
⇒ 交付件 `2026-09-23-ic-caliber-p1p7-cb.md` L34 那条「可直跑」的复跑命令**次日跑不通**。

本件＝**按产物重建的只读版**（产物：`00-Inbox/Pending-Review/2026-09-23-ic-caliber-p1p7-cb.md`）。
原件含**写动作**（改 `AGENTS.md` 版本号），**直接重跑会二次改版本** ⇒ 故重建为**只读核验**：只读、只打印、零写盘。

【核验什么】
  1. `AGENTS.md` 字节数 + md5（与 `Get-FileHash -Algorithm MD5` 对齐）
  2. §C 的 `| **P1**` … `| **P7**` 各命中（期望 **7/7**）
  3. `^rule_version_for_pollers:` **字段唯一**（期望 1 处）+ 取值
  4. 顶层 `^version:` 取值（**只报不判** —— 版本号由 DSH 统一升，本器不置喙）

用法：
    python cb_agents_md_p1p7_check.py                # 默认核 Obsidian 库的 AGENTS.md
    python cb_agents_md_p1p7_check.py <路径>
    python cb_agents_md_p1p7_check.py --selftest     # 内联样本自测（零临时文件）
退出码：0 = 7/7 且版本字段唯一；1 = 有缺口；2 = 用法错
"""
from __future__ import annotations

import hashlib
import io
import re
import sys

DEFAULT_AGENTS = r"G:\Obsidian\AI_Project_Memory\AGENTS.md"

P_HIT = re.compile(r"^\|\s*\*\*P([1-7])\*\*", re.M)
VER_FIELD = re.compile(r"^rule_version_for_pollers:\s*(\S+)", re.M)
TOP_VER = re.compile(r"^version:\s*(\S+)", re.M)


def check(raw: bytes, path: str = "<bytes>") -> tuple[int, list[str]]:
    text = raw.decode("utf-8-sig", errors="replace")
    errs: list[str] = []

    hits = sorted({int(m.group(1)) for m in P_HIT.finditer(text)})
    missing = [n for n in range(1, 8) if n not in hits]
    if missing:
        errs.append("  ❌ §C 缺规则行: " + ", ".join("P%d" % n for n in missing))

    vers = VER_FIELD.findall(text)
    if len(vers) != 1:
        errs.append("  ❌ `rule_version_for_pollers` 字段 %d 处（期望 1）" % len(vers))

    top = TOP_VER.findall(text)
    out = [
        "  文件 : %s" % path,
        "  字节 : %d" % len(raw),
        "  md5  : %s" % hashlib.md5(raw).hexdigest(),
        "  §C   : P 命中 %d/7 %s" % (len(hits), hits),
        "  rule_version_for_pollers: %s（字段 %d 处）" % (vers[0] if len(vers) == 1 else "<未取到>", len(vers)),
        "  顶层 version: %s（只报不判）" % (top[0] if top else "<无>"),
    ]
    return (1 if errs else 0), out + errs


_HEAD = "# t\n\nversion: v9.9.9\nrule_version_for_pollers: v9.9.9\n\n"
_ROWS = "".join("| **P%d** | 名 | 条件 | 动作 | 实测 |\n" % n for n in range(1, 8))


def selftest() -> int:
    cases = [
        ("① 正常：7/7 + 版本字段唯一", _HEAD + _ROWS, 0),
        ("② 缺 P3（必红）", _HEAD + _ROWS.replace("| **P3** | 名 | 条件 | 动作 | 实测 |\n", ""), 1),
        ("③ 版本字段重复 2 处（必红）",
         _HEAD.replace("rule_version_for_pollers: v9.9.9", "rule_version_for_pollers: v9.9.9\nrule_version_for_pollers: v9.9.9") + _ROWS, 1),
    ]
    total = passed = 0
    print("=" * 70)
    print("cb_agents_md_p1p7_check.py --selftest")
    print("=" * 70)
    for name, txt, want in cases:
        rc, msgs = check(txt.encode("utf-8"), "<sample>")
        total += 1
        passed += (rc == want)
        print("  [%s] %-34s want_rc=%d got_rc=%d" % ("PASS" if rc == want else "FAIL", name, want, rc))
        for m in msgs[3:]:
            print("          " + m)
    print("-" * 70)
    print("selftest: %d/%d PASS" % (passed, total))
    return 0 if passed == total else 1


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        return selftest()
    path = args[0] if args else DEFAULT_AGENTS
    try:
        raw = io.open(path, "rb").read()
    except OSError as e:
        print("❌ 读不到 %s: %s" % (path, e))
        return 2
    rc, lines = check(raw, path)
    print("=== P1–P7 落规则层·只读核验 ===")
    print("\n".join(lines))
    print("✅ 7/7 命中 + 版本字段唯一" if rc == 0 else "❌ 存在缺口（见上）")
    return rc


if __name__ == "__main__":
    sys.exit(main())
