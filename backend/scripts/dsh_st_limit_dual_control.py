# -*- coding: utf-8 -*-
"""ST 档位 P0 · 双向对照量具（只读，直接调用生产代码，不另写一套规则）

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_st_limit_dual_control.py

设计要点（防「两套实现可一起错」）：
  · 「旧档」= 直接调用生产函数 limit_prices(pre, code, is_st=True)   → 现网行为
  · 「新档」= 直接调用生产函数 limit_prices(pre, code, is_st=False)  → 修完后的期望值
    （因为 ST 专属档已取消，修完后 is_st 对档位不再有影响 ⇒ 新期望 = 当作非 ST）
  · 判据 = 「跌/涨停价」比较，**不是裸百分比**（含取整，北交所 ROUND_DOWN）

判据（修复前应有的读数）：
  A. 旧档下「实际价突破旧限价」的行数 = 数百（主板 300+）  ← 证明现行档位是错的
  B. 新档下同批「突破新限价」的行数 = 0                    ← 证明新档能容纳全部真实成交
  C. 非 ST 行：旧档 == 新档（差 0 行）                      ← 阴性对照：本次改动不碰非 ST
修复后重跑：A 应跌到 0（因为 is_st=True 与 False 同值）。
"""
import os
import sqlite3
import sys
from collections import defaultdict
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
SINCE = "2026-08-01"
EPS = Decimal("0.000001")


def board_of(code: str) -> str:
    p = code.split(".")[0]
    if p.startswith(("688", "689")):
        return "科创板"
    if p.startswith(("300", "301")):
        return "创业板"
    if code.endswith(".BJ"):
        return "北交所"
    return "主板"


con = sqlite3.connect(DB, uri=True)
c = con.cursor()
st_names = {r[0]: r[1] for r in c.execute("SELECT ts_code, name FROM stock_basic WHERE name LIKE '%ST%'")}
print("名含 ST 的股票 =", len(st_names))

rows = list(c.execute(
    "SELECT ts_code, trade_date, close, pre_close FROM kline_daily "
    "WHERE trade_date >= ? AND pre_close IS NOT NULL AND pre_close > 0", (SINCE,)))
print("窗口 {} 起 · kline_daily 行 = {}".format(SINCE, len(rows)))

stat = defaultdict(lambda: {"n": 0, "over_old": 0, "over_new": 0, "samples": []})
nst = {"n": 0, "diff": 0, "samples": []}

for code, d, close, pre in rows:
    pre_d = Decimal(str(pre))
    dp = Decimal(str(close))
    is_st = code in st_names
    up_old, dn_old = mr.limit_prices(pre_d, code, is_st=True)
    up_new, dn_new = mr.limit_prices(pre_d, code, is_st=False)

    if not is_st:
        nst["n"] += 1
        if (up_old, dn_old) != (up_new, dn_new):
            nst["diff"] += 1
            if len(nst["samples"]) < 3:
                nst["samples"].append((code, d, str(pre_d), str(up_old), str(up_new)))
        continue

    b = board_of(code)
    s = stat[b]
    s["n"] += 1
    # 突破 = 实际价 > 涨停价 或 < 跌停价（严格大于/小于，含取整后的限价）
    if dp > up_old + EPS or dp < dn_old - EPS:
        s["over_old"] += 1
        if len(s["samples"]) < 3:
            s["samples"].append((code, st_names.get(code, ""), d, str(pre_d), str(dp),
                                 str(up_old), str(up_new)))
    if dp > up_new + EPS or dp < dn_new - EPS:
        s["over_new"] += 1

print("\n=== A/B 判据：ST 股 ===")
print("{:<8s} {:>7s} {:>12s} {:>12s}".format("板块", "行数", "旧档越界", "新档越界"))
tot_old = tot_new = 0
for b in ("主板", "创业板", "科创板", "北交所"):
    s = stat[b]
    tot_old += s["over_old"]
    tot_new += s["over_new"]
    print("{:<8s} {:>7d} {:>12d} {:>12d}".format(b, s["n"], s["over_old"], s["over_new"]))
print("{:<8s} {:>7s} {:>12d} {:>12d}".format("合计", "", tot_old, tot_new))

print("\n越界样本（旧档越界 ⇒ 现行代码会把这些真实成交判成『非法报价』）：")
for b in ("主板", "创业板", "科创板", "北交所"):
    for s in stat[b]["samples"]:
        code, name, d, pre, close, uo, un = s
        print("  {:10s} {:8s} {} pre={:>6s} close={:>6s} 旧涨停={:>6s} 新涨停={:>6s}".format(
            code, name, d, pre, close, uo, un))

print("\n=== C 非 ST 回归基线（**锁的是规则本身，不是数据**）===")
# ⚠️ DSH 2026-09-24 09:3x 自查修正：本段第一版把指纹算在**数据行**上，
#   结果数据每天长（203,042 → 203,046）⇒ 跨天指纹必然变 ⇒ 该判据**不可用于跨天回归**。
#   正确的锁 = **规则表 + 取整行为**（与数据无关）；数据行数只作信息报出。
import hashlib
h_rule = hashlib.sha256()
for k in sorted(mr._LIMIT_PCT):
    h_rule.update("{}={}\n".format(k, mr._LIMIT_PCT[k]).encode())
for probe in ("600519.SH", "300750.SZ", "688981.SH", "920000.BJ", "430047.BJ"):
    h_rule.update("{}|{}|{}\n".format(
        probe, mr._rounding_for(probe), mr.limit_pct(probe)).encode())
for probe in ("600519.SH", "920000.BJ"):
    h_rule.update("{}|round(10.005)={}\n".format(
        probe, mr._round_price(Decimal("10.005"), probe)).encode())

n_nst = sum(1 for code, d, close, pre in rows if code not in st_names)
print("  非 ST 行数 = {}（**随数据增长，仅作信息，不参与判定**）".format(n_nst))
print("  规则指纹 sha256(档位表 + 取整行为) = {}".format(h_rule.hexdigest()))
print("  `_LIMIT_PCT` 表 = {}".format({k: str(v) for k, v in mr._LIMIT_PCT.items()}))
print("  ⇒ **修复后本指纹必须逐位不变**（它只含规则、不含数据）；数据行数变化不算违规。")

print("\n=== 结论 ===")
print("  A 旧档越界 = {} ⇒ {}".format(tot_old, "❌ 现行档位错误（应有数百）" if tot_old else "0（修复后应为此值）"))
print("  B 新档越界 = {} ⇒ {}".format(tot_new, "✅ 新档能容纳全部真实成交" if tot_new == 0 else "❌ 新档仍有越界 ⇒ 还有别的规则没建模"))
print("  C 见上：修复后指纹必须逐位不变（本项不看红绿，看『同/不同』）")
con.close()
