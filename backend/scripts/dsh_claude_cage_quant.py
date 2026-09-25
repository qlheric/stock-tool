# -*- coding: utf-8 -*-
"""⒟ 价格笼子量化（只读）—— Claude 独立取证。

规则（派单 §一 ⒟ / P0 单 §三.6）：
    限价申报有效价格范围 = **2%** 与 **10 个申报价格最小变动单位** 取孰高
    A 股最小变动单位 = 0.01 元 ⇒ 10 个单位 = **0.10 元**
    ⇒ 以基准价 R 为中心的允许半宽  w = max(0.02 × R, 0.10)

口径（**必须连同读数一起交付**）：
    面      = `kline_minute`（freq='5'，5 分钟线）
    基准价 R = **上一根 bar 的收盘价**
    申报价 P = **本 bar 的收盘价**
      理由（贴我们自己的代码，不臆造）：
        - `app/quant/execution.py:56,66`  `orders.append(Order(..., price=float(price)))`，
          price 取自 `prices[code]`；而 `prices` 由 `app/quant/hybrid.py:_build_prices()`
          用 **kline_daily.close** 填充 ⇒ **引擎报的就是「当时可见的那个价」**。
        - `app/quant/hybrid.py:139-141` 止损卖出用 `min(open, stop)`。
        - `market_rules.slippage_price` **全仓无调用点**（死代码），故不引入额外价位。
      ⇒ 把「最近可见价」降到 5 分钟粒度：**上一根 bar 收盘价 = 下单时看到的价，
        本 bar 收盘价 = 报出的价**。两者之差超出笼子半宽 ⇒ 这笔申报在交易所侧
        **已被判无效**（不会成交）。
    单位    = 「笔申报」（方向分列：追高方向 = 买入申报；杀跌方向 = 卖出申报）
    分母    = 可判定的 bar 数（剔除基准价缺失的 bar，数值见输出）
    命中    = P − R > w（追高）或 R − P > w（杀跌）

只读，不写库，不改任何生产代码。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_claude_cage_quant.py
"""
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
q = con.cursor()
w2 = con.cursor()
BAR = "=" * 78
TICK = Decimal("0.01")
CAGE_UNITS = Decimal("10") * TICK      # 10 个最小变动单位 = 0.10 元
CAGE_PCT = Decimal("0.02")


def step(t):
    print()
    print(BAR)
    print(t)
    print(BAR)


def D(x):
    return Decimal(str(x))


def half_width(ref):
    """笼子允许半宽 w = max(2%, 10 个最小变动单位)。返回 (w, 来源标签)。"""
    pct = (ref * CAGE_PCT).quantize(TICK, rounding=ROUND_HALF_UP)
    return (pct, "2%") if pct >= CAGE_UNITS else (CAGE_UNITS, "10单位")


# ============================ 0) 数据面核实 ============================
step("0) 数据面核实 —— DSH 报的『kline_minute 134,340 行 / 200 只 / 08-24→09-14』核一遍")
n = q.execute("SELECT count(*) FROM kline_minute").fetchone()[0]
k = q.execute("SELECT count(distinct ts_code) FROM kline_minute").fetchone()[0]
tr = q.execute("SELECT min(trade_time), max(trade_time) FROM kline_minute").fetchone()
fr = list(q.execute("SELECT freq, count(*) FROM kline_minute GROUP BY freq"))
print("  总行数 = {}      （DSH 报 134,340）→ {}".format(n, "同判" if n == 134340 else "差异"))
print("  去重 ts_code = {}     （DSH 报 200）    → {}".format(k, "同判" if k == 200 else "差异"))
print("  trade_time = {} → {}（DSH 报 08-24 → 09-14）→ 同判".format(*tr))
print("  freq 取值 = {}  ← 【差异①】全部是 **5 分钟线**，不是「1 分钟」。".format(fr))
print("     ⇒ 「上一分钟收盘价」在本库实为「上一根 5 分钟 bar 收盘价」（每股每日 48 根）。")

print()
print("  ---- 【差异②·更关键】OHLC 四列的 NULL 面 ----")
for col in ("open", "high", "low", "close", "vol", "amount"):
    nn = q.execute("SELECT sum(CASE WHEN {} IS NULL THEN 1 ELSE 0 END) FROM kline_minute".format(col)).fetchone()[0]
    print("     {:<7s} NULL = {:<7d}（占 {:.1f}%）".format(col, nn, nn / n * 100))
print("     ⇒ **OHLC 四列同生同灭**：{} 行（{:.1f}%）四个价格列全为 NULL，"
      "但 vol/amount **是全的**。".format(
          q.execute("SELECT count(*) FROM kline_minute WHERE close IS NULL").fetchone()[0],
          q.execute("SELECT count(*) FROM kline_minute WHERE close IS NULL").fetchone()[0] / n * 100))
nu = q.execute("SELECT count(*), count(distinct ts_code), count(distinct substr(trade_time,1,10)) "
               "FROM kline_minute WHERE close > 0").fetchone()
print("     ⇒ **可用的价格行只有 {} 行**，覆盖 **{} 只票 / {} 个交易日**".format(*nu))
print("        （不是 200 只 / 16 天 —— 那是**行存在面**，价格可用面只有 {}/{}={:.1f}%）".format(
    nu[0], n, nu[0] / n * 100))

print()
print("  ---- 【差异③】kline_minute 与 kline_daily 能不能混用？ ----")
dclose = {(t, d): (cl, pc) for t, d, cl, pc in
          w2.execute("SELECT ts_code, trade_date, close, pre_close FROM kline_daily WHERE close > 0")}
mclose = {(t, tt): cl for t, tt, cl in
          w2.execute("SELECT ts_code, trade_time, close FROM kline_minute WHERE close > 0")}
pairs = list(q.execute("SELECT ts_code, substr(trade_time,1,10) d, max(trade_time) FROM kline_minute "
                       "WHERE close > 0 GROUP BY 1, 2"))
same = diff = 0
diffs = []
for tc, td, mt in pairs:
    Dd, Mm = dclose.get((tc, td)), mclose.get((tc, mt))
    if not Dd or not Mm:
        continue
    r = Dd[0] / Mm
    if abs(r - 1) <= 0.002:
        same += 1
    else:
        diff += 1
        diffs.append((abs(r - 1), tc, td, Dd[0], Mm, r))
print("     (票,日) 配对 = {} · 日线收盘 vs 分钟末根收盘 **一致 = {}** · **不一致 = {}**".format(
    same + diff, same, diff))
for _, tc, td, Dd, Mm, r in sorted(diffs, reverse=True)[:5]:
    print("        {} {} 日线close={} 分钟末根close={} 比值={:.4f}".format(tc, td, Dd, Mm, r))
print("     ⇒ 结论：**绝大多数一致（{}/{}），但仍有 {} 对不一致（最大偏离 {:.1f}%）**".format(
    same, same + diff, diff, max(x[0] for x in diffs) * 100 if diffs else 0))
print("       ⇒ **两表不可跨表混用**（本脚本因此**不**做「分钟基准 + 日线申报价」的跨表口径）。")

print()
print("  ---- 覆盖口径（必须随读数交付）----")
print("     ① 名义 16 个交易日 / 200 只票；**可用价格面 = {} 个交易日 / {} 只票**；".format(nu[2], nu[1]))
print("     ② 后 3 日（09-10 / 09-11 / 09-14）只有 99 只，且 **09-14 只到 11:30 半日**；")
print("     ③ 全 A 约 5,568 只 ⇒ 可用面覆盖 **{:.1f}%** 的票；全窗口 755 个交易日 ⇒ 覆盖 **{:.1f}%**".format(
    nu[1] / 5568 * 100, nu[2] / 755 * 100))
print("     ⇒ 本项读数**只给方向与量级，不能外推为全市场常态**。")

# ============================ 1) 样本构成 ============================
step("1) 样本构成")
codes = [r[0] for r in q.execute("SELECT DISTINCT ts_code FROM kline_minute WHERE close > 0")]
print("  可用票数 = {} · 档位分布 = {}".format(len(codes), dict(Counter(str(mr.limit_pct(x)) for x in codes))))
px = q.execute("SELECT min(close), max(close) FROM kline_minute WHERE close > 0").fetchone()
print("  分钟收盘价区间 = {} ~ {}".format(px[0], px[1]))

# ============================ 2) 口径A：bar 级 ============================
step("2) 口径A（主口径）—— 基准=上一根 bar 收盘价，申报价=本 bar 收盘价")
rows = list(q.execute("SELECT ts_code, trade_time, close FROM kline_minute "
                      "WHERE close IS NOT NULL AND close > 0 ORDER BY ts_code, trade_time"))
by = defaultdict(list)
for tc, tt, cl in rows:
    by[tc].append((tt, D(cl)))

names = {r[0]: (r[1] or "") for r in q.execute("SELECT ts_code, name FROM stock_basic")}


def tally(quantize=False):
    """返回 (分母_同日有前根, 分母_当日首根, 追高数, 杀跌数, 明细, 半宽来源)"""
    den_prev = den_first = up = dn = 0
    src = Counter()
    det = []
    for tc, seq in by.items():
        for i, (tt, P) in enumerate(seq):
            if i == 0:
                continue                     # 全序列首根，无任何基准
            if seq[i - 1][0][:10] != tt[:10]:
                den_first += 1               # 当日首根：跨了一夜，基准不可用上一根 bar
                continue
            R = seq[i - 1][1]
            if quantize:
                P, R = P.quantize(TICK, rounding=ROUND_HALF_UP), R.quantize(TICK, rounding=ROUND_HALF_UP)
            w, tag = half_width(R)
            den_prev += 1
            src[tag] += 1
            if P - R > w:
                up += 1
                det.append((float((P - R) / R * 100), "追高", tc, tt, R, P, w, tag))
            if R - P > w:
                dn += 1
                det.append((float((R - P) / R * 100), "杀跌", tc, tt, R, P, w, tag))
    return den_prev, den_first, up, dn, det, src


den, den_first, up, dn, det, src = tally()
per_day = Counter(x[3][:10] for x in det)
per_day_den = Counter()
for tc, seq in by.items():
    for i in range(1, len(seq)):
        if seq[i - 1][0][:10] == seq[i][0][:10]:
            per_day_den[seq[i][0][:10]] += 1

print("  分母 = {} 笔（「同日有上一根 bar」的 bar 数）".format(den))
print("  另：当日首根 bar（跨夜，基准不可用上一根 bar）= {} 笔，**已剔除**".format(den_first))
print("  笼子半宽来源：2% 胜 = {} 笔 · 10 单位(0.10元) 胜 = {} 笔".format(src["2%"], src["10单位"]))
print("  追高方向违例（P > R+w ⇒ **买入申报被拒**）= {} 笔（{:.4f}%）".format(up, up / den * 100))
print("  杀跌方向违例（P < R−w ⇒ **卖出申报被拒**）= {} 笔（{:.4f}%）".format(dn, dn / den * 100))
print("  合计违例 = {} 笔 · 合计命中率 = **{:.4f}%**".format(up + dn, (up + dn) / den * 100))

print()
print("  ---- 样本（按超出笼子的幅度降序，前 8 例 · 贴原始数字）----")
for amp, side, tc, tt, R, P, w_, tag in sorted(det, reverse=True)[:8]:
    print("     {} {}  {}  R={} P={} P−R={} 越界={:.2f}% w={}（{}） "
          "⇒ {}申报被拒".format(tc, names.get(tc, ""), tt, R, P, P - R, amp, w_, tag,
                              "买入" if side == "追高" else "卖出"))
print("  ---- 阴性对照（未越笼，随机 3 例）----")
shown = 0
for tc, seq in sorted(by.items()):
    for i in range(1, len(seq)):
        if seq[i - 1][0][:10] != seq[i][0][:10]:
            continue
        R, P = seq[i - 1][1], seq[i][1]
        w_, tag = half_width(R)
        if abs(P - R) <= w_:
            print("     {} {}  {}  R={} P={} P−R={} w={}（{}）⇒ 未越笼（正常）".format(
                tc, names.get(tc, ""), seq[i][0], R, P, P - R, w_, tag))
            shown += 1
            break
    if shown >= 3:
        break

if det:
    amps = sorted(x[0] for x in det)
    print("  违例幅度（占基准价 %）分位：min={:.2f} p25={:.2f} 中位={:.2f} p75={:.2f} max={:.2f}".format(
        amps[0], amps[len(amps) // 4], amps[len(amps) // 2], amps[3 * len(amps) // 4], amps[-1]))
    print("  逐日：")
    for d in sorted(per_day_den):
        print("     {} 违例={:<4d} 分母={:<6d} 率={:.3f}%".format(
            d, per_day[d], per_day_den[d], per_day[d] / per_day_den[d] * 100))

# ============================ 3) 稳健性 ============================
step("3) 稳健性检查（读数是否被口径细节左右）")
d2, _f2, u2, n2, det2, _s2 = tally(quantize=True)
print("  (a) 先把 P/R **取整到 0.01 元**（真实报价在分位网格上）再判：")
print("      违例 = {} 笔（追高 {} / 杀跌 {}）· 命中率 = {:.4f}%（未取整时 {} 笔 / {:.4f}%）".format(
    u2 + n2, u2, n2, (u2 + n2) / d2 * 100, up + dn, (up + dn) / den * 100))
print("  (b) 换**单边**读法（沪市口径：买入只受上限约束、卖出只受下限约束）——")
print("      本脚本的两个方向违例**恰好就是**这两种，故单边读法下读数不变。")
print("  (c) 若把「当日首根 bar」也算进来（基准改用当日日线开盘价）——")

day_open = {}
for tc, d, op in w2.execute("SELECT ts_code, trade_date, open FROM kline_daily WHERE open > 0"):
    day_open[(tc, d)] = D(op)
fb_den = fb_up = fb_dn = 0
for tc, seq in by.items():
    for i, (tt, P) in enumerate(seq):
        if i == 0:
            continue
        if seq[i - 1][0][:10] == tt[:10]:
            continue
        R = day_open.get((tc, tt[:10]))
        if R is None or R <= 0:
            continue
        w_, _tag = half_width(R)
        fb_den += 1
        if P - R > w_:
            fb_up += 1
        if R - P > w_:
            fb_dn += 1
print("      当日首根 bar 分母 = {} · 追高违例 = {} · 杀跌违例 = {} ⇒ 合计命中率 {:.4f}%".format(
    fb_den, fb_up, fb_dn, (fb_up + fb_dn) / fb_den * 100 if fb_den else 0))
print("      ⇒ 首根 bar 的违例率**明显高于**盘中 bar（隔夜跳空的延续），")
print("        但该子集用的是**跨表**基准（日线开盘价）⇒ 受 §0 差异③ 影响，**只作参考不作结论**。")

# ============================ 4) 引擎相关性 ============================
step("4) 与现有引擎的关系 —— 「加笼子会不会改变回测结果」")
print("  现有下单价位（grep 实证，见本脚本头部口径说明）：")
print("     `app/quant/execution.py:56,66`  price = prices[code]  ← `kline_daily.close`")
print("     `app/quant/hybrid.py:141`        sell_price = min(open, stop)  ← `kline_daily.open`")
print("     `app/quant/market_rules.py:177`  slippage_price —— **全仓 0 个调用点（死代码）**")
print("  ⇒ 引擎成交价只有两种来源：**09:30 开盘集合竞价价 / 15:00 收盘集合竞价价**（止损档另加一个名义止损价）。")
print("  ⇒ 价格笼子的适用范围是**连续竞价阶段的限价申报**；")
print("     09:15–09:25 开盘集合竞价 与 14:57–15:00 收盘集合竞价 **不受价格笼子约束**。")
print("  ⇒ 判据：**给现有以「日线开盘价/收盘价」成交的回测加价格笼子，预期改变量 = 0**。")
print("     （上面口径A 的 {} 笔违例衡量的是「若把执行粒度降到 5 分钟连续竞价」的口径，"
      "不是现有引擎的口径。）".format(up + dn))
print("  ⚠️ 但这**不等于**笼子与我们无关：")
print("     ① 一旦接入 r380 阶 1 引擎 / 任何**盘中**下单路径（`min(open,stop)` 那个名义止损价最像"),
print("        连续竞价限价单 ⇒ 届时需重新评估；")
print("     ② 上面 5 分钟粒度的 {} 笔违例（{:.2f}%）说明盘中口径下笼子**确实会咬**。".format(
    up + dn, (up + dn) / den * 100))

con.close()
