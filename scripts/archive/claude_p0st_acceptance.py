# -*- coding: utf-8 -*-
"""P0「ST 档位废除」单 · 验收机检（只读 · 判据 3 + 两处口径一致性）

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\claude_p0st_acceptance.py

判据：
  甲 **拆名行为等价**：`stock_basic` 全表，「旧实现」`is_st_5pct`（从改动前的 `.bak` 件加载，
     不经生产模块）与「新实现」`emotion_service.is_st_by_name` 判定**集合差 = 空集**。
     ⇒ 证明改名是纯改名、零行为变更。
  乙 **两处口径一致**：`emotion_service._limit_pct_for(name, symbol)` 与
     `market_rules.limit_pct(ts_code, is_st)` 在 stock_basic 全表、`is_st` 取 True/False
     两种情况下**档位差 = 空集**。
     ⇒ 证明「同一事实两处口径」已同批改（v1.8.71①：改一处 = 没改）。
  附 登记：`is_excluded`（选股排除名单）与 `is_st_by_name`（是否 ST）的**分歧集**
     —— 两者**本就不该相等**（09-23 已裁定「拆名，不合并」），此处只登记、不判红。
"""
import glob
import importlib.machinery
import importlib.util
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# stderr 口径（门 `2026-09-20-r290-systemexit-stderr-scan-claude.py`）：本件有**字符串形态**
# `SystemExit("找不到改动前的 .bak 件 …")` ⇒ 拒绝消息必走 stderr，裸调下按本机 CP936 写出 ⇒ 乱码。
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from app.quant import market_rules as mr            # noqa: E402
from app.services.emotion_service import (          # noqa: E402
    _limit_pct_for,
    is_st_by_name,
)
from app.services.screener_service import is_excluded  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"


def load_old_is_st_5pct():
    """从改动前的 .bak 件加载旧实现（importlib 直载文件，不经过生产模块）。"""
    pats = glob.glob(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "app", "services", "emotion_service.py.bak-claude-p0st-*"))
    if not pats:
        raise SystemExit("找不到改动前的 .bak 件 ⇒ 无法做拆名对照（甲）")
    bak = sorted(pats)[-1]
    # 注意：`.bak-*` 后缀不是 `.py`，`spec_from_file_location` 推不出 loader（返回 None）
    # ⇒ 必须显式给 SourceFileLoader（本脚本第一版就栽在这）。
    loader = importlib.machinery.SourceFileLoader("_emotion_bak", bak)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return bak, mod.is_st_5pct


con = sqlite3.connect(DB, uri=True)
rows = list(con.execute("SELECT ts_code, symbol, name FROM stock_basic"))
print("stock_basic 全表行数 =", len(rows))
con.close()

bak_path, old_is_st_5pct = load_old_is_st_5pct()
print("旧实现来源 =", os.path.basename(bak_path))

# ---------- 甲：拆名行为等价 ----------
old_set = {tc for tc, _sym, nm in rows if old_is_st_5pct(nm)}
new_set = {tc for tc, _sym, nm in rows if is_st_by_name(nm)}
only_old = sorted(old_set - new_set)
only_new = sorted(new_set - old_set)
print("\n=== 甲 拆名行为等价（旧 is_st_5pct vs 新 is_st_by_name）===")
print("  旧判 ST = {} 只 / 新判 ST = {} 只".format(len(old_set), len(new_set)))
print("  集合差：仅旧有 = {} / 仅新有 = {}".format(len(only_old), len(only_new)))
print("  ⇒ {}".format("✅ 空集，纯改名零行为变更" if not only_old and not only_new else
                     "❌ 非空集 ⇒ 改名动了行为：{}".format((only_old + only_new)[:5])))

# ---------- 乙：两处口径一致 ----------
mismatch = []
for tc, sym, nm in rows:
    for is_st in (True, False):
        em = _limit_pct_for(nm, sym)                 # emotion 侧：注意第二参是 6 位 symbol
        mr_ = float(mr.limit_pct(tc, is_st=is_st))   # market_rules 侧：按 ts_code 分板
        if abs(em - mr_) > 1e-9:
            mismatch.append((tc, nm, is_st, em, mr_))
print("\n=== 乙 两处口径一致（emotion._limit_pct_for vs market_rules.limit_pct）===")
print("  比对组合数 = {}（{} 只 × is_st 两种）".format(len(rows) * 2, len(rows)))
print("  档位分歧 = {}".format(len(mismatch)))
print("  ⇒ {}".format("✅ 空集，两处同批改后一致" if not mismatch else
                     "❌ 仍有分歧：{}".format(mismatch[:5])))

# ---------- 附：登记（不判红）----------
excl_set = {tc for tc, _sym, nm in rows if is_excluded(nm)}
diff = sorted(excl_set - new_set)
print("\n=== 附 登记：is_excluded 与 is_st_by_name 的分歧集（本就不该相等）===")
print("  is_excluded = {} 只 / is_st_by_name = {} 只 / 仅 is_excluded 有 = {} 只".format(
    len(excl_set), len(new_set), len(diff)))
con = sqlite3.connect(DB, uri=True)
for tc in diff:
    nm = con.execute("SELECT name FROM stock_basic WHERE ts_code=?", (tc,)).fetchone()[0]
    print("    {} {}".format(tc, nm))
con.close()
print("  ⇒ 预期形态：应全为 N/C 新股（属「选股排除」面，不属「是否 ST」面）")
