# -*- coding: utf-8 -*-
"""市场规则台账 · 机器校对量具（只看不写）

做两件事：
  1) 把台账件里 ```ledger 块声明的**值**与 `app.quant.market_rules` 代码里的**实测值**逐条对比
     ⇒ **差异即工作清单**；退出码 0 = 全一致。
  2) 把台账里标着「待补 / 未取证」的规则列为**待办**打出来。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_market_rules_ledger_check.py
"""
import glob
import os
import re
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

LEDGER_GLOB = r"G:\Obsidian\AI_Project_Memory\03-Knowledge\*市场规则台账*.md"


def find_ledger() -> str | None:
    hits = sorted(glob.glob(LEDGER_GLOB))
    return hits[-1] if hits else None


def parse_block(text: str) -> dict:
    """解析 ```ledger 块。支持行尾 `# known-open: <单号>` 标注已知未修项。"""
    m = re.search(r"```ledger\s*\n(.*?)```", text, re.S)
    if not m:
        return {}
    out = {}
    for ln in m.group(1).splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if "=" not in ln:
            continue
        ko = re.search(r"known-open:\s*([^\s)）]+)", ln)
        body = ln.split("#", 1)[0]
        k, v = body.split("=", 1)
        out[k.strip()] = (v.strip(), ko.group(1) if ko else None)
    return out


def actual() -> dict:
    """代码实测值。"""
    d = {}
    d["commission_rate"] = float(mr.COMMISSION_RATE)
    d["commission_min"] = float(mr.COMMISSION_MIN)
    d["stamp_tax_rate"] = float(mr.STAMP_TAX_RATE)
    d["transfer_fee_rate"] = float(mr.TRANSFER_FEE_RATE)
    d["slippage_rate"] = float(mr.SLIPPAGE_RATE)
    d["limit_pct_main"] = float(mr.limit_pct("600519.SH"))
    d["limit_pct_gem"] = float(mr.limit_pct("300750.SZ"))
    d["limit_pct_star"] = float(mr.limit_pct("688981.SH"))
    d["limit_pct_bj"] = float(mr.limit_pct("920000.BJ"))
    # 一手 = 100 股。注意：不能用 round_lot(1) 当探针 —— 它的语义是「把股数取整到整手」，
    # round_lot(1) 本就应返回 0（1 股不足一手）。DSH 2026-09-24 01:1x 第一版就踩了这个，
    # 现改用「100 股不动 + 150 股向下取整为 100」双探针。
    # 2026-09-24 Claude 修 `round_lot` 签名（板块感知后 `ts_code` 必填）时同步本探针 ——
    # 否则旧单参调用在此 **TypeError 崩栈**，「改完自动转 ✅」不成立（DSH 原探针未预见）。
    d["lot_size"] = (mr.round_lot(100, "600519.SH")
                     if mr.round_lot(150, "600519.SH") == 100 else -1)
    # 申报数量是否**按板块**区分（科创板 ≥200 股且 1 股递增；北交所 ≥100 股且 1 股递增）。
    # 探针 = round_lot 是否接受 ts_code 参数。
    d["round_lot_board_aware"] = "ts_code" in mr.round_lot.__code__.co_varnames
    # ST 是否已与所属板块一致
    probes = ["600519.SH", "300750.SZ", "688981.SH", "920000.BJ"]
    d["st_equals_board"] = all(
        mr.limit_pct(c, is_st=True) == mr.limit_pct(c, is_st=False) for c in probes)
    return d


def main() -> int:
    path = find_ledger()
    if not path:
        print("❌ 找不到台账件（glob: {}）".format(LEDGER_GLOB))
        return 2
    print("台账件 = {}".format(path))
    text = open(path, encoding="utf-8", errors="replace").read()
    declared = parse_block(text)
    if not declared:
        print("❌ 台账里找不到 ```ledger 块")
        return 2
    act = actual()

    print("\n{:<22s} {:>12s} {:>12s}  {}".format("规则键", "台账声明", "代码实测", "判定"))
    print("-" * 62)
    bad = 0
    known_open = 0
    for k, pair in declared.items():
        dv, ko = pair
        av = act.get(k)
        if av is None:
            print("{:<22s} {:>12s} {:>12s}  ⚠️ 量具未实现该键".format(k, dv, "—"))
            bad += 1
            continue
        # 布尔型键：台账声明写 `true`/`false`，量具实测是 Python bool ⇒ 必须走布尔比较。
        # 2026-09-24 Claude 修：原判断只写了 `st_equals_board` 一个键，**同形的
        # `round_lot_board_aware` 被漏掉** ⇒ 它永远落到 `Decimal("true")` 解析失败那一支，
        # 即便按板修好也**只会一直显示 ⏳**（DSH「改完自动转 ✅」在这键上不成立）。
        if k in ("st_equals_board", "round_lot_board_aware"):
            dv_b = dv.lower() == "true"
            ok = (dv_b == bool(av))
            if ok:
                print("{:<22s} {:>12s} {:>12s}  ✅".format(k, str(dv_b), str(bool(av))))
            elif ko:
                known_open += 1
                print("{:<22s} {:>12s} {:>12s}  ⏳ 已知未修 · 已立项 {}".format(k, str(dv_b), str(bool(av)), ko))
            else:
                bad += 1
                print("{:<22s} {:>12s} {:>12s}  ❌ 不符".format(k, str(dv_b), str(bool(av))))
            continue
        try:
            ok = Decimal(str(dv)) == Decimal(str(av))
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            print("{:<22s} {:>12s} {:>12s}  ✅".format(k, dv, str(av)))
        elif ko:
            # 已知未修但已立项：报 ⏳ 而不是 ❌，且不计入 bad（避免"永远红 ⇒ 被无视"）
            known_open += 1
            print("{:<22s} {:>12s} {:>12s}  ⏳ 已知未修 · 已立项 {}".format(k, dv, str(av), ko))
        else:
            bad += 1
            print("{:<22s} {:>12s} {:>12s}  ❌ 不符".format(k, dv, str(av)))

    print("\n== 台账里标着「待补 / 未取证」的规则（待办，不是错误）==")
    n_todo = 0
    for ln in text.splitlines():
        if ln.strip().startswith("|") and ("待补" in ln or "未取证" in ln):
            cells = [c.strip() for c in ln.strip("|").split("|")]
            n_todo += 1
            print("   #{} {}".format(cells[0] if cells else "?", " | ".join(cells[1:4])[:80]))
    print("   共 {} 条".format(n_todo))

    print("\n== 结论 ==")
    if known_open:
        print("  ⏳ {} 项「已知未修 · 已立项」—— 修完自动转绿，**不阻塞**".format(known_open))
    if bad:
        print("  ❌ {} 项意外不符 ⇒ 这就是当前的工作清单".format(bad))
        return 1
    print("  ✅ 无意外不符（台账与代码一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
