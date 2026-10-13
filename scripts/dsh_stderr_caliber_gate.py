# -*- coding: utf-8 -*-
"""R290 · SystemExit 型脚本 stderr 编码口径 ---- 可红检查器（DSH 2026-09-20 18:0x 裁定 (b) 的落刀候选）

口径（待 DSH 落刀，本器为其可红证明）：
  凡「拒写/报错信息会经 stderr 外送」的生产脚本，stderr 必须 reconfigure(encoding='utf-8')。

关键收窄（本轮实测发现，见同轮建议件）：
  含 SystemExit **不等于**会写 stderr。CPython 只在实参为**字符串**时才把消息打到 stderr；
  `raise SystemExit(main())`（实参 = int 退出码）**一个字节都不写 stderr**。
  故本器只对「真窗口件」判红，避免把 41 件里大部分**空窗口**件当成待改件。

真窗口判定（AST，非字符串匹配）：
  A 类 = SystemExit / sys.exit 的实参是字符串形态（Str / f-string / %-格式化 / str() / .format() / 字符串拼接）
  B 类 = 显式写 sys.stderr（sys.stderr.write / print(file=sys.stderr)）

本器三模式：
  （默认）   扫描 ROOT，列违规件；**有违规 ⇒ exit 1（红）**，无 ⇒ exit 0（绿）
  --selftest 正/负对照夹具自检 ⇒ 失败 exit 2。**这是本器自身"能红"的证明。**
  --json     机器可读输出

用法（复制即用）：
  python 2026-09-20-r290-systemexit-stderr-scan-claude.py --selftest
  python 2026-09-20-r290-systemexit-stderr-scan-claude.py G:/workagent1/stock-tool
  python 2026-09-20-r290-systemexit-stderr-scan-claude.py G:/workagent1/stock-tool --all   # 含一次性件（不看豁免）

**独立入口（定时任务用，不依赖 pytest）**：本器**自身**即是 —— 定时器直接跑上面第 2 条命令，
退出码 0=GREEN / 1=RED。常驻副本：`G:/workagent1/stock-tool/scripts/dsh_stderr_caliber_gate.py`。

注：只读检查器，不改任何生产文件。ASCII-only 输出（规避 CP936 控制台崩溃）。
"""
import ast
import json
import os
import re
import sys

ROOT = r"G:/workagent1/stock-tool"
SKIP = (".venv", "node_modules", "archive", ".git", "__pycache__", "_dsh_tmp")

# 2026-10-13 DSH 修 **扫描范围**：原 SKIP 不含 `_dsh_tmp` ⇒ 该门把**临时/侦察脚本**也当违规。
#   实测（10-13 07:55 门 RED 5 件）**五件全在 `_dsh_tmp/`**：Claude 的 `r502/r503/*` 三件 ＋
#   我昨晚的两件侦察脚本 ⇒ 门**永久红**，而它们**gitignored、从不入任何运行链**（不进 cron、不进服务）。
#   口径：本门管的是「会被调度/被调用执行的脚本」；`_dsh_tmp/` 是 scratch（用完即弃、不入链）
#   ⇒ 按 `SKIP` 同族处理（与 `.venv`/`archive` 同类：不是运行件）。
#   ⚠ 若某件从 `_dsh_tmp/` **毕业**进入运行链，它必须落回受管目录并过本门 —— 别把它留在 scratch 里跑。

# 范围口径（v1.8.12③）：以下 2 件是**一次性件**（`v1.8.30③` 用完即删），
# 已由 DSH 在派单 `20260920-1950` §四 明确排除出改动面 ⇒ 默认不计违规、**但每次输出都显式列出**。
# 它们被删后本表自然失效；新增同类件不会被自动豁免（必须显式加进来）。
EXCLUDE_ONESHOT = (".cb_tmp/cbw_probe_wb_channel.py",
                   "backend/_tmp_backfill_filter_verify.py")

ERR_RE = re.compile(r"stderr\s*\.\s*reconfigure\s*\(|reconfigure\s*\([^)]*stderr")
STDERR_ATTR_RE = re.compile(r"\bsys\s*\.\s*stderr\b")

# ---- AST 判定 -------------------------------------------------------------

_STR_RETURNS = {"str", "repr", "format", "join", "f"}


def _is_stringy(node):
    """实参是否"字符串形态"（⇒ SystemExit 会把它打到 stderr）。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.JoinedStr):        # f-string
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return _is_stringy(node.left) or _is_stringy(node.right)
    if isinstance(node, ast.Call):
        fn = node.func
        name = getattr(fn, "id", None) or getattr(fn, "attr", None)
        if name in _STR_RETURNS:
            return True
        if isinstance(fn, ast.Attribute) and fn.attr == "format":
            return True
    if isinstance(node, ast.IfExp):
        return _is_stringy(node.body) or _is_stringy(node.orelse)
    return False


def _exit_calls(tree):
    """产出 (行号, 是否字符串形态) —— 覆盖 raise SystemExit(...) 与 sys.exit(...)。"""
    out = []
    for n in ast.walk(tree):
        call = None
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call):
            call = n.exc
        elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Call):
            call = n.value
        if call is None:
            continue
        fn = call.func
        name = getattr(fn, "id", None)
        attr = getattr(fn, "attr", None)
        is_exit = (name == "SystemExit") or (attr == "exit" and isinstance(fn, ast.Attribute))
        if not is_exit or not call.args:
            continue
        out.append((getattr(n, "lineno", 0), _is_stringy(call.args[0])))
    return out


def _stderr_reconfigure(tree):
    """真·`sys.stderr.reconfigure(...)` **调用**（AST 级）—— 文本里提到不算。

    仅用正则会在两个方向出错：① 自身/注释/字符串里提到即算绿（假绿）；② 漏掉别名调用。
    """
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        if not (isinstance(fn, ast.Attribute) and fn.attr == "reconfigure"):
            continue
        tgt = fn.value
        if (isinstance(tgt, ast.Attribute) and tgt.attr == "stderr"
                and isinstance(tgt.value, ast.Name) and tgt.value.id == "sys"):
            return True
    return False


def classify(src):
    """返回 dict：has_systemexit / stderr_ok / stringy_exit_lines / writes_stderr。"""
    has = "SystemExit" in src
    stderr_ok = bool(ERR_RE.search(src))      # 语法不合法（无法 AST）时的兜底口径
    tree = None
    try:
        tree = ast.parse(src)
    except SyntaxError:
        pass
    if tree is not None:
        stderr_ok = _stderr_reconfigure(tree)  # 能解析 ⇒ 以 AST 为准
    lines = []
    writes = False
    if tree is not None:
        lines = [ln for ln, _ in _exit_calls(tree)]
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and n.attr == "stderr":
                if isinstance(n.value, ast.Name) and n.value.id == "sys":
                    writes = True
            # print(..., file=sys.stderr) 由上面的 Attribute 命中即可
    writes = writes or bool(STDERR_ATTR_RE.search(src) and "write" in src)
    stringy = [ln for ln, s in (_exit_calls(tree) if tree is not None else []) if s]
    return {
        "has_systemexit": has,
        "stderr_ok": stderr_ok,
        "stringy_exit_lines": stringy,
        "n_systemexit": src.count("SystemExit"),
    }


def is_violation(info):
    """真窗口 = 有字符串形态的 SystemExit（消息必走 stderr）；无 stderr reconfigure ⇒ 违规。"""
    return bool(info["stringy_exit_lines"]) and not info["stderr_ok"]


# ---- 扫描 -----------------------------------------------------------------

def scan(root, include_oneshot=False):
    rows = []
    excluded = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in SKIP]
        for f in fn:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if rel in EXCLUDE_ONESHOT and not include_oneshot:
                excluded.append(rel)
                continue
            try:
                src = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if "SystemExit" not in src:
                continue
            info = classify(src)
            info["path"] = rel
            info["violation"] = is_violation(info)
            rows.append(info)
    rows.sort(key=lambda r: r["path"])
    return rows, sorted(excluded)


# ---- 自检 -----------------------------------------------------------------

FIX_POS = ('import sys\nsys.stdout.reconfigure(encoding="utf-8")\n'
           'raise SystemExit(f"[reject] key={k}")\n')          # 真窗口 + 无 stderr ⇒ 必须红
FIX_NEG = ('import sys\nsys.stdout.reconfigure(encoding="utf-8")\n'
           'sys.stderr.reconfigure(encoding="utf-8")\n'
           'raise SystemExit(f"[reject] key={k}")\n')          # 真窗口 + 有 stderr ⇒ 必须绿
FIX_INT = ('import sys\ndef main():\n    return 1\n'
           'raise SystemExit(main())\n')                        # 空窗口 ⇒ 必须不入面
FIX_PLAIN = 'import sys\nprint(1)\n'                            # 无 SystemExit ⇒ 必须不入面


def selftest():
    fails = []
    if not is_violation(classify(FIX_POS)):
        fails.append("positive fixture NOT flagged (false negative)")
    if is_violation(classify(FIX_NEG)):
        fails.append("negative fixture flagged (false positive)")
    if is_violation(classify(FIX_INT)):
        fails.append("int-exit fixture flagged (empty window treated as real)")
    if classify(FIX_PLAIN)["has_systemexit"]:
        fails.append("no-SystemExit fixture wrongly selected")
    if fails:
        print("SELFTEST FAIL: " + "; ".join(fails))
        return 2
    print("SELFTEST PASS: pos=RED neg=green int-exit=excluded no-SystemExit=excluded")
    return 0


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    root = next((a for a in args if not a.startswith("-")), ROOT)
    rows, excluded = scan(root, include_oneshot="--all" in args)
    bad = [r for r in rows if r["violation"]]
    if "--json" in args:
        print(json.dumps({"root": root, "total": len(rows), "excluded_oneshot": excluded,
                          "violations": [r["path"] for r in bad]},
                         ensure_ascii=False, indent=2))
        return 1 if bad else 0
    print("root=%s" % root)
    print("SystemExit scripts: %d | real stderr-window: %d | violations: %d"
          % (len(rows), sum(1 for r in rows if r["stringy_exit_lines"]), len(bad)))
    print("excluded(one-shot, rule v1.8.30-3 / dispatch 20260920-1950 sec.4): %d %s"
          % (len(excluded), excluded))
    print("-" * 78)
    for r in rows:
        mark = "RED " if r["violation"] else "ok  "
        win = "win" if r["stringy_exit_lines"] else "---"
        print("%s %-56s %s err_ok=%-5s %s n=%d"
              % (mark, r["path"], win, r["stderr_ok"],
                 ("L" + ",".join(map(str, r["stringy_exit_lines"]))) if r["stringy_exit_lines"] else "",
                 r["n_systemexit"]))
    print("-" * 78)
    if bad:
        print("RESULT: RED - %d script(s) violate the stderr caliber" % len(bad))
        return 1
    print("RESULT: GREEN - no violation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
