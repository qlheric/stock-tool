# -*- coding: utf-8 -*-
"""R446 能红验证：对 Phase 4 实现注入 4 个**真缺陷**，确认测试在**指定断言**上变红。

派单 §三.③ 原文：「红点须落在**指定那条断言**上（防『假红』：崩进 except 也算红 =
验的是它会崩，不是我抓得住）」。⇒ 本脚本逐条注入、跑**指定测试**、校验失败断言文本，
跑完**无条件还原**（finally）。

用法：`python scripts/claude_r446_mutation_check.py`
"""
import subprocess
import sys
from pathlib import Path

# 中文 Windows 默认控制台是 GBK：本脚本末尾打印 `⇒`，不重配会 UnicodeEncodeError
# （同 v1.8.76 坑）。必须放在任何输出之前。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(r"G:\workagent1\stock-tool")
SRC = ROOT / "backend" / "app" / "services" / "strategy_evolve_params.py"
PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"

# (缺陷名, 原串, 注入串, 目标测试, 期望失败断言里的关键词)
MUTANTS = [
    (
        "M1 未分类组也入池",
        '        if not bd or bd == "未分类":\n',
        '        if not bd:\n',
        "tests/test_phase4_board_params.py::test_unclassified_never_saved "
        "tests/test_phase4_board_params.py::test_board_pools_excludes_unclassified",
        "未分类",
    ),
    (
        "M2 回退链缺第三级 (全部,board)",
        '            ("全部", board),\n',
        '            ("全部", "__MUTANT__"),\n',
        "tests/test_phase4_board_params.py::test_fallback_chain_four_levels",
        "回退链错级",
    ),
    (
        "M3 票池过滤被短路",
        "            if allow is not None and ts not in allow:\n",
        "            if False and ts not in allow:\n",
        "tests/test_phase4_board_params.py::test_evaluate_params_allow_filters_pool "
        "tests/test_phase4_board_params.py::test_only_qualified_group_gets_board_params",
        "allow",
    ),
    (
        "M4 落库丢掉 board 维度",
        "                    board=board, environment=environment)\n",
        '                    board="全部", environment="全部")\n',
        "tests/test_phase4_board_params.py::test_board_rows_only_added_by_gate_on",
        "开启态",
    ),
]

orig = SRC.read_bytes()
results = []
try:
    for name, old, new, tests, kw in MUTANTS:
        text = orig.decode("utf-8")
        assert text.count(old) == 1, "锚点命中 %d 次：%s" % (text.count(old), name)
        SRC.write_bytes(text.replace(old, new).encode("utf-8"))
        p = subprocess.run(
            [str(PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests.split()],
            cwd=str(ROOT / "backend"), capture_output=True, text=True, encoding="utf-8",
            errors="replace", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
        )
        out = (p.stdout or "") + (p.stderr or "")
        red = p.returncode != 0
        kw_hit = kw in out
        results.append((name, red, kw_hit, p.returncode))
        print("[%s] 变红=%s 命中期望断言关键词(%r)=%s rc=%d"
              % ("OK" if (red and kw_hit) else "!!", red, kw, kw_hit, p.returncode))
finally:
    SRC.write_bytes(orig)
    print("已无条件还原:", SRC)

ok = all(r[1] and r[2] for r in results)
print("\n能红验证汇总: %d/%d 条达标 ⇒ %s"
      % (sum(1 for r in results if r[1] and r[2]), len(results),
         "全部通过" if ok else "有未达标项，见上"))
sys.exit(0 if ok else 1)
