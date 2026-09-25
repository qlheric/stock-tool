# -*- coding: utf-8 -*-
"""涨跌停「边界情形」四项缺口的机械取证量具（只读）。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_limit_edge_cases_probe.py

对每一项给出「可测 / 不可测」明确结论 + 量化读数 + 阴性结论口径。
只读；不改任何生产代码。
"""
import os
import re
import sqlite3
import sys
from collections import defaultdict
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()
con.row_factory = None

print("=" * 78)
print("⒜ 新股上市前 5 个交易日 / 退市整理首日 / 重新上市首日 —— 「无涨跌幅限制」")
print("=" * 78)

# 交易日历（用 kline_daily 的去重交易日）
days = [r[0] for r in c.execute("SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date")]
day_idx = {d: i for i, d in enumerate(days)}
print("  交易日数 = {}（{} → {}）".format(len(days), days[0] if days else "-", days[-1] if days else "-"))

# 各股 kline 覆盖
rows = list(c.execute("SELECT ts_code, trade_date, close, pre_close FROM kline_daily "
                      "WHERE pre_close IS NOT NULL AND pre_close > 0"))
by_code = defaultdict(list)
for code, d, close, pre in rows:
    by_code[code].append((d, close, pre))

# 上市日
life = {}
for code, ld in c.execute("SELECT ts_code, list_date FROM stock_basic"):
    s = re.sub(r"\D", "", str(ld or ""))
    life[code] = s if len(s) == 8 else None

n_first5_rows = 0
n_over = 0
over_samples = []
n_second_to_fifth = 0
for code, seq in by_code.items():
    seq.sort()
    first5 = seq[:5]
    for i, (d, close, pre) in enumerate(first5):
        if i == 0:
            continue  # 首日：本来就没有 pre_close（我们靠「无昨收 ⇒ 放行」覆盖）
        n_second_to_fifth += 1
        pre_d, dp = Decimal(str(pre)), Decimal(str(close))
        limit = mr.limit_pct(code, is_st=False)
        up = (pre_d * (1 + limit)).quantize(Decimal("0.01"))
        pct = float((dp - pre_d) / pre_d) * 100
        if abs(pct) > float(limit) * 100 + 0.8:  # 0.8pp 容取整
            n_over += 1
            if len(over_samples) < 6:
                over_samples.append((code, d, str(pre_d), str(dp), round(pct, 2), str(limit)))

print("  上市后第 2–5 个交易日的样本行 = {}".format(n_second_to_fifth))
print("  其中实际|Δ| 超过该股板块普通档（+0.8pp 取整容差）的行 = {}".format(n_over))
for s in over_samples:
    print("     {} {} pre={} close={} Δ={}% 板块档={}".format(*s))
print("  ⇒ 判据：若 >0 ⇒ 「无涨跌幅限制」是真事，且我们**会**按普通档误判这些交易日。")

# 退市整理 / 重新上市 可识别性
cols = [r[1] for r in c.execute("PRAGMA table_info(stock_basic)")]
has_delist = any("delist" in x or "退" in x for x in cols)
print("  `stock_basic` 列 = {}".format(cols))
print("  退市整理/重新上市 可识别字段 = {}".format("有" if has_delist else "❌ 无 ⇒ 本项【不可识别】，不臆造判据"))

print()
print("=" * 78)
print("⒝ 退市整理股：前收盘 ≤ 0.05 元 ⇒ 限制为绝对 0.01 元")
print("=" * 78)
n_low = c.execute("SELECT count(*) FROM kline_daily WHERE pre_close > 0 AND pre_close <= 0.05").fetchone()[0]
print("  kline_daily 中 0 < pre_close ≤ 0.05 的行 = {}".format(n_low))
lo = c.execute("SELECT min(close), max(close) FROM kline_daily WHERE close > 0").fetchone()
print("  kline_daily 收盘价区间 = {} ~ {}".format(lo[0], lo[1]))
print("  ⇒ 判据：样本为 0 ⇒ 当前库内**不产生**该缺口的实际影响（潜伏，非活体）；")
print("     但一旦出现仙股/退市整理股，百分比模型会算错 —— 属**预防性缺口**。")

print()
print("=" * 78)
print("⒞ 北交所风险警示股：单日累计买入单只 ≤ 20 万股")
print("=" * 78)
bj_st = [r[0] for r in c.execute("SELECT ts_code FROM stock_basic WHERE name LIKE '%ST%' AND ts_code LIKE '%.BJ'")]
print("  库内北交所 ST 股 = {} 只：{}".format(len(bj_st), bj_st[:8]))
print("  我们是否有「会下 >20 万股单笔」的路径 —— 看现有仓位/下单模型：")
hits = []
for root, _dirs, files in os.walk(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
    if any(x in root for x in (".venv", "__pycache__", "tests")):
        continue
    for fn in files:
        if not fn.endswith(".py"):
            continue
        fp = os.path.join(root, fn)
        try:
            txt = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for m in re.finditer(r"(?m)^.*(round_lot|qty|lot)\s*=.*$", txt):
            if "200000" in m.group(0) or "20_0000" in m.group(0):
                hits.append((fp, m.group(0).strip()[:100]))
print("  命中「20 万股上限」的代码 = {} 处".format(len(hits)))
for h in hits[:5]:
    print("     {}: {}".format(h[0].split("stock-tool")[-1], h[1]))
print("  ⇒ 判据：若 0 处 ⇒ 我们**当前无该路径**，属预防性缺口（等真做北交所 ST 交易时再补）。")

print()
print("=" * 78)
print("⒟ 价格笼子（限价申报有效范围 = 2% 与 10 个最小变动单位取孰高）")
print("=" * 78)
print("  可测性判定：价格笼子的基准是**最近成交价（盘中逐笔）**，而非昨收。")
print("  我们现有的日线仓库（kline_daily / indicator_daily）**没有逐笔或盘口数据**：")
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
for t in tabs:
    if any(k in t.lower() for k in ("tick", "minute", "min_", "quote", "order", "trade")):
        try:
            n = c.execute("SELECT count(*) FROM {}".format(t)).fetchone()[0]
        except Exception:
            n = "?"
        print("     候选表 {:24s} 行={}".format(t, n))
print("  ⚠️ 自查修正（我的第一版结论下得太满）：我们**其实有分时数据** ——")
try:
    mc = c.execute("SELECT count(*), count(distinct ts_code), min(trade_time), max(trade_time) "
                   "FROM kline_minute").fetchone()
    print("     `kline_minute`：行={} · 股票={} 只 · 时间 {} → {}".format(*mc))
    print("     ⇒ 价格笼子的基准（最近成交价）**可用分钟收盘价作代理** ⇒ 本项**可部分量化**，")
    print("       但覆盖面窄（{} 只 / 约 3 周），结论普适性有限，须在回执里标明覆盖口径。".format(mc[1]))
except Exception as e:  # noqa: BLE001
    print("     `kline_minute` 读取失败：{}".format(str(e)[:80]))
    print("     ⇒ 本项【不可用现有数据量化】")

print()
print("=" * 78)
print("汇总（供裁决建议表使用）")
print("=" * 78)
print("  ⒜ 无涨跌幅限制      ：可测 · 第2–5日越档行 = {} ⇒ {}".format(
    n_over, "真命中" if n_over else "未观察到"))
print("  ⒝ 退市整理绝对额档   ：可测 · 样本 = {} ⇒ {}".format(n_low, "真命中" if n_low else "潜伏（非活体）"))
print("  ⒞ 北交所 20 万股上限 ：弱可测 · 代码命中 = {} ⇒ {}".format(len(hits), "有路径" if hits else "当前无路径（预防性）"))
print("  ⒟ 价格笼子          ：**不可测**（缺盘中数据）")
con.close()
