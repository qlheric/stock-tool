# -*- coding: utf-8 -*-
"""ST 身份口径自核（只读 · 派单 `20260924-0008` §二.3）

派单原文：
> 补 **`is_st` 自核**（`r381` 的 ST 口径取证已过我亲验：注册制板块含 ST = **57 只**；
> 另有 `emotion 204 / screener 208 / 仅 screener 4` 的口径分歧——**先自核，别改口径**）

本脚本把 DSH 点名的**四个数字**逐个复算，对齐口径后判定分歧性质：
  ① emotion 口径 `is_st_by_name(name)` 为 True 的只数
  ② screener 口径 `is_excluded(name)` 为 True 的只数
  ③ 仅 screener 为 True（emotion 为 False）的只数 —— **分歧面**
  ④ 注册制板块（`30` / `68` 前缀）含 ST 的只数

**只读**：DB 以 `mode=ro` 打开；不写任何表、不改任何代码。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\claude_st_caliber_recheck.py
"""
import os
import sqlite3
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.emotion_service import is_st_by_name   # noqa: E402
from app.services.screener_service import is_excluded    # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
# 注册制板块前缀：创业板 `30` / 科创板 `68`（北交所 `8/4/92` 不属「注册制」这一档提法）
REG_PREFIXES = ("30", "68")


def main() -> int:
    con = sqlite3.connect(DB, uri=True)
    rows = con.execute("SELECT ts_code, name FROM stock_basic").fetchall()
    con.close()

    n_total = len(rows)
    emo = [c for c, n in rows if is_st_by_name(n or "")]
    scr = [c for c, n in rows if is_excluded(n or "")]
    emo_set, scr_set = set(emo), set(scr)
    only_scr = sorted(scr_set - emo_set)
    only_emo = sorted(emo_set - scr_set)
    reg_st = sorted(c for c, n in rows
                    if (c or "").split(".")[0].zfill(6).startswith(REG_PREFIXES)
                    and is_st_by_name(n or ""))

    print("采集刻口径：全部来自 stock_basic 当前快照（只读）")
    print("标的池总数 = {}".format(n_total))
    print()
    print("① emotion  is_st_by_name  为 True = {} 只".format(len(emo)))
    print("② screener is_excluded    为 True = {} 只".format(len(scr)))
    print("③ 仅 screener 为 True（分歧面）      = {} 只".format(len(only_scr)))
    print("   仅 emotion 为 True（反向分歧）     = {} 只".format(len(only_emo)))
    print("④ 注册制板块（30/68）含 ST           = {} 只".format(len(reg_st)))
    print()

    name_by = dict(rows)
    if only_scr:
        print("== 分歧面逐只（③）==")
        for c in only_scr:
            print("   {} {:<12s} emotion={} screener={}".format(
                c, name_by.get(c, ""), is_st_by_name(name_by.get(c, "") or ""),
                is_excluded(name_by.get(c, "") or "")))
    if only_emo:
        print("== 反向分歧逐只 ==")
        for c in only_emo:
            print("   {} {:<12s}".format(c, name_by.get(c, "")))
    print()
    print("== ④ 注册制 ST 逐只 ==")
    for c in reg_st:
        print("   {} {}".format(c, name_by.get(c, "")))

    # 首字符分布 —— 用于判定「分歧面」是否为 N/C 新股这类形态（而非真 ST 漏判）
    print()
    print("== 分歧面名称首字符分布（判形态）==")
    print("   " + str(Counter((name_by.get(c, "") or "?")[0] for c in only_scr)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
