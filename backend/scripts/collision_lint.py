"""碰撞清单格式校验器（输出契约 v1.1）。

首轮教训：三票格式各异（一票带后缀 / 一票裸码加「待核」/ 一票裸码）⇒ **连机器归集都做不到**。
本器把契约变成**可执行的门**：不合规就别交。

v1.1 变更（`2026-09-23` · 派单 `20260923-2112` 要求 2）
--------------------------------------------------------
「依据出处」判据原为**只认文件式**：

    旧: r"\\.(json|md|txt|csv)(?::|\\b)|:\\s*data\\."

**实测漏判**（DSH 亲跑）：`kline_daily.close`（表.字段）／`腾讯行情`（接口）都被判成
「未写到文件/字段」⇒ **把合规清单误红**；而 DSH 是**读了源码才知道该写什么**、连造三次阴性样本才造出绿。
⇒ v1.1 把判据扩到 **三类可接受写法**：

    ① 文件式：    `行业精选.json` · `notes.md` · `d:/x/y.csv` · `data.txt:120`（可带行号）
    ② 表.字段式： `kline_daily.close` · `: data.kline_daily` · `daily_basic.pe_ttm`
    ③ 接口式：    `https://qt.gtimg.cn/...` · `腾讯行情` · `东财接口` · `akshare` · `tushare` · `baostock` · `问财`

**仍判红**（三类都不像）：
    - 纯数字/裸码：`600519`
    - 空／占位：`待核` · `—` · `TBD`
    - 只有中文名而无来源：`行业精选`（无 `.json`、无接口词）

用法：
    python collision_lint.py <清单.md> [<清单2.md> ...]
    python collision_lint.py --selftest      # 双向对照自测（① 裸码→非0 ② 表.字段→0）
退出码：0 = 全合规；1 = 有不合规（可当 CI 门）；2 = 用法错

自测为何内联：`--selftest` 的样本**写在源码里**、不落任何 `_tmp_*` 文件 ——
本单的由头正是「回执引了临时脚本、次日跑不通」，故回归样本必须**随脚本自身长命**。
"""
from __future__ import annotations

import re
import sys

# 中文 Windows 控制台默认 GBK ⇒ 打印 ✅/❌ 会抛 UnicodeEncodeError，
# 使【合规清单】也返回非 0（＝一个只会红的门，与本器要解决的正是同一个病）。
# 此处强制 stdout 为 UTF-8，把判据与宿主控制台代码页解耦。
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

TS = re.compile(r"\d{6}\.(?:SH|SZ|BJ)")
BARE = re.compile(r"(?<!\d)(\d{6})(?!\d)")          # 裸码（无后缀）
PLACEHOLDER = re.compile(r"待核|待查|—|--|未知|TBD|\?")
REQUIRED_COLS = ("ts_code", "口径", "数据时点", "依据")

# ---- v1.1 依据出处：三类可接受写法（见 docstring） ----
SRC_FILE = r"\.(json|md|txt|csv|db|parquet|xlsx)(?::\d+|\b)"
SRC_TABLE = r"(?<![A-Za-z0-9_])[A-Za-z_]\w*\.[A-Za-z_]\w*"   # 表.字段（左端须字母/下划线 ⇒ 排除 600519.SH）
SRC_API = (r"https?://|\bapi\b|接口|行情|akshare|tushare|baostock|问财|东财|同花顺|新浪|腾讯")
SRC_HINT = re.compile("|".join((SRC_FILE, SRC_TABLE, SRC_API)), re.IGNORECASE)

SRC_EXAMPLES_OK = "行业精选.json / data.txt:120 / kline_daily.close / : data.kline_daily / https://... / 腾讯行情 / akshare"


def split_row(line: str, ncol: int | None = None) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def lint_text(text: str, tag: str = "<text>") -> tuple[int, list[str]]:
    """纯函数：不碰文件系统（自测可直接喂字符串，零临时文件）。"""
    errs: list[str] = []
    lines = text.splitlines(keepends=True)

    # 定位表头（含 ts_code 的表）
    hi = None
    for i, ln in enumerate(lines):
        if "ts_code" in ln and ln.strip().startswith("|"):
            hi = i
            break
    if hi is None:
        return 1, ["❌ 找不到含 `ts_code` 的选股表（v1 要求清单必须用表格）"]

    hdr = split_row(lines[hi])
    hdr_norm = [h.replace("*", "").replace("`", "").strip() for h in hdr]
    for need in REQUIRED_COLS:
        if not any(need in h for h in hdr_norm):
            errs.append(f"❌ 表头缺列「{need}」—— v1 强制 6 字段：ts_code | 名称 | 口径 | 数据时点 | 依据出处 | 置信度")

    ci = {k: next((i for i, h in enumerate(hdr_norm) if k in h), None) for k in REQUIRED_COLS}
    rows = 0
    for ln in lines[hi + 2:]:
        if not ln.strip().startswith("|"):
            if rows and ln.strip() and not ln.strip().startswith("|"):
                break
            continue
        cells = split_row(ln)
        if len(cells) < 2 or set("".join(cells)) <= set("-: "):
            continue
        rows += 1
        tc = cells[ci["ts_code"]] if ci.get("ts_code") is not None and ci["ts_code"] < len(cells) else ""
        # 1) ts_code 必须带后缀
        if not TS.search(tc):
            bare = BARE.search(tc)
            hint = "（写成裸码，须补交易所后缀）" if bare else ""
            place = "（含占位写法如「待核」）" if PLACEHOLDER.search(tc) else ""
            errs.append(f"  行{rows}: ts_code 不合规 → `{tc}`{hint}{place}")
        # 2) 口径 / 数据时点 必填
        for k in ("口径", "数据时点"):
            if ci.get(k) is not None and ci[k] < len(cells):
                v = cells[ci[k]]
                if not v or PLACEHOLDER.search(v):
                    errs.append(f"  行{rows}: 「{k}」为空或占位 → `{v}`（v1 的这列是灵魂，交集靠它解释）")
        # 3) 依据出处须命中 文件 / 表.字段 / 接口 三类之一（v1.1 放宽）
        if ci.get("依据") is not None and ci["依据"] < len(cells):
            v = cells[ci["依据"]]
            if not SRC_HINT.search(v):
                errs.append(
                    f"  行{rows}: 「依据出处」三类都没命中 → `{v[:40]}`"
                    f"（可接受写法：{SRC_EXAMPLES_OK}）"
                )

    if rows == 0:
        errs.append("❌ 表里没有数据行")
    return (1 if errs else 0), ([f"  共 {rows} 条"] + errs if errs else [f"  ✅ {rows} 条全部合规"])


def lint(path: str) -> tuple[int, list[str]]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return lint_text(f.read(), path)


# --------------------------------------------------------------------------
# 双向对照自测（改前/改后的判据差异被固化在此）
#   每例只改「依据出处」一列，其余全合规 ⇒ 退出码差异只可能来自该判据
# --------------------------------------------------------------------------
_HEAD = "| ts_code | 名称 | 口径 | 数据时点 | 依据出处 | 置信度 |\n|:--|:--|:--|:--|:--|:--|\n"


def _sample(src: str) -> str:
    return _HEAD + f"| 600519.SH | 贵州茅台 | 日线收盘 | 2026-09-22 | {src} | 高 |\n"


SELFTEST = [
    ("① [必红] 依据=纯裸码 600519", _sample("600519"), 1),
    ("② [必绿] 依据=表.字段 kline_daily.close", _sample("kline_daily.close"), 0),
    ("③ [必绿] 依据=表.字段 : data.kline_daily", _sample(": data.kline_daily"), 0),
    ("④ [必绿] 依据=接口 腾讯行情", _sample("腾讯行情"), 0),
    ("⑤ [必绿] 依据=表.字段 daily_basic.pe_ttm", _sample("daily_basic.pe_ttm"), 0),
    ("⑥ [必绿] 依据=文件 行业精选.json", _sample("行业精选.json"), 0),
    ("⑦ [必红] 依据=空占位 待核", _sample("待核"), 1),
    ("⑧ [必红] 依据=中文名无来源 行业精选", _sample("行业精选"), 1),
    ("⑨ [必红] ts_code 裸码 + 依据合规（两判据独立）",
     _HEAD + "| 600519 | 贵州茅台 | 日线收盘 | 2026-09-22 | kline_daily.close | 高 |\n", 1),
]


def selftest() -> int:
    total = passed = 0
    print("=" * 76)
    print("collision_lint.py --selftest（双向对照 · 样本内联、零临时文件）")
    print("=" * 76)
    for name, text, want_rc in SELFTEST:
        rc, msgs = lint_text(text)
        total += 1
        ok = (rc == want_rc)
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}  want_rc={want_rc} got_rc={rc}")
        for m in msgs:
            print(f"          {m.strip()}")
    print("-" * 76)
    print(f"selftest: {passed}/{total} PASS")
    # 显式打印「双向对照」两行（DSH 要求的形态）
    rc_bare, _ = lint_text(_sample("600519"))
    rc_tbl, _ = lint_text(_sample("kline_daily.close"))
    print(f"双向对照: 裸码 → rc={rc_bare}（非 0 期望 {rc_bare != 0}） | 表.字段 → rc={rc_tbl}（0 期望 {rc_tbl == 0}）")
    return 0 if passed == total else 1


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    if sys.argv[1] == "--selftest":
        return selftest()
    bad = 0
    for p in sys.argv[1:]:
        print(f"=== {p} ===")
        rc, msgs = lint(p)
        print("\n".join(msgs))
        bad |= rc
        print()
    print("✅ 全部合规" if not bad else "❌ 存在不合规项 ⇒ 按 v1 契约修好再交")
    return bad


if __name__ == "__main__":
    sys.exit(main())
