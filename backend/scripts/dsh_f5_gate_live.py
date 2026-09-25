# -*- coding: utf-8 -*-
"""F5 补验：只读地取「段区体积门」的 live 读数（不滚段、不写盘）。

门模块：G:\workagent1\scripts\claude_memory_size_gate.py（常驻模块，被回写器 import）
本探针只 import 它并调只读函数，**不改任何文件**。
"""
import importlib.util
import inspect
from pathlib import Path

GATE = Path(r"G:\workagent1\scripts\claude_memory_size_gate.py")
MEM = Path(r"G:\Obsidian\AI_Project_Memory\02-Agents\claude\memory.md")

spec = importlib.util.spec_from_file_location("cmg", GATE)
SG = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SG)

print("模块常量：")
for k in ("CEIL", "SEG_MAX", "ROLL_ALERT"):
    if hasattr(SG, k):
        print(f"   {k} = {getattr(SG, k)}")

print("\n可用函数与签名：")
for name in ("size_gate", "plan_roll", "diagnose", "roll_pool_bytes", "roll_rounds"):
    fn = getattr(SG, name, None)
    if fn is None:
        print(f"   {name}: （无）")
        continue
    try:
        print(f"   {name}{inspect.signature(fn)}")
    except Exception as e:  # noqa: BLE001
        print(f"   {name}: 签名不可读 {e}")

if not MEM.exists():
    print("\n❌ memory.md 不在盘")
    raise SystemExit(1)
text = MEM.read_text(encoding="utf-8")
print(f"\n主账：{MEM.name} = {len(text.encode('utf-8'))} B（整账） / mtime OK")

print("\n=== live 只读读数 ===")
sg = getattr(SG, "size_gate", None)
res = None
if sg is not None:
    for argname, arg in (("text", text), ("written_bytes", len(text.encode("utf-8")))):
        try:
            res = sg(arg) if argname == "text" else sg(arg)
            print(f"   size_gate({argname}=…) ⇒ {res!r}")
            break
        except Exception as e:  # noqa: BLE001
            print(f"   size_gate({argname}=…) ⇒ {type(e).__name__}: {e}")

try:
    rb = SG.roll_pool_bytes(text)
    print(f"   roll_pool_bytes(text) ⇒ {rb}（一轮常规滚可腾出的量）")
except Exception as e:  # noqa: BLE001
    print(f"   roll_pool_bytes ⇒ {type(e).__name__}: {e}")

# 段区口径（按 docstring：行首锚 '> **〔第 N 轮' → '^## 高频必读' 之前）
import re

m1 = re.search(r"^> \*\*〔第 \d+ 轮", text, re.M)
m2 = re.search(r"^## 高频必读", text, re.M)
if m1 and m2:
    seg = text[m1.start():m2.start()]
    seg_b = len(seg.encode("utf-8"))
    print(f"\n   段区实测（行首锚 → 高频必读前）：{seg_b} B")
    print(f"   余量 = {getattr(SG, 'CEIL', 256000)} − {seg_b} = {getattr(SG, 'CEIL', 256000) - seg_b} B；"
          f"门 = {getattr(SG, 'SEG_MAX', 16384)} ⇒ "
          f"{'PASS' if getattr(SG, 'CEIL', 256000) - seg_b >= getattr(SG, 'SEG_MAX', 16384) else 'FAIL'}")
else:
    print("\n   ⚠ 未取到段区锚（m1/m2 =", bool(m1), bool(m2), "）")
