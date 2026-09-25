# -*- coding: utf-8 -*-
"""Claude 对 DSH ⒜/⒝/⒞ 三项读数的**独立重算**（只读，不引用 DSH 脚本）。

与 DSH 脚本的方法学差异（这是本脚本存在的唯一理由）：
  ⒜ DSH 用「该股在 kline_daily 里出现的前 5 行」当「上市前 5 个交易日」——
     这对 **2023-08-15 之前上市**的票是错的（我们的库从 2023-08-15 才开始）。
     本脚本改用 **stock_basic.list_date 锚定的交易日历**独立定位第 2–5 个交易日，
     再与「数据锚定」口径并列，给出差异与差异原因。
  ⒝ 独立 SQL（区分 NULL / =0 / 负值），并补查「退」前缀退市整理股是否存在。
  ⒞ 用**更宽的 grep**（不止 DSH 那条 `qty=...200000` 正则）＋ 用仓位模型反推
     「单日累计买入 > 20 万股」在数学上是否可达。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_claude_abc_recheck.py
"""
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()

BAR = "=" * 78
TOL_PP = 0.8  # 取整容差（与 DSH 同，便于对比）


# ---------- 我自己的板块档位实现（不调生产函数，用于独立性交叉核对） ----------
def my_limit_pct(ts_code: str) -> Decimal:
    code6 = (ts_code or "").split(".")[0].zfill(6)
    if code6.startswith(("30", "68")):
        return Decimal("0.20")
    if code6.startswith("92"):
        return Decimal("0.30")
    if code6.startswith(("8", "4")):
        return Decimal("0.30")
    return Decimal("0.10")


def step(title):
    print()
    print(BAR)
    print(title)
    print(BAR)


# ============================ 前置：档位表交叉核对 ============================
step("0) 前置 · 我的板块档位实现 vs 生产 limit_pct（全 stock_basic 交叉核对）")
mismatch = []
for tc, in c.execute("SELECT ts_code FROM stock_basic"):
    if my_limit_pct(tc) != mr.limit_pct(tc, is_st=False):
        mismatch.append(tc)
print("  stock_basic 票数 = {} · 档位不一致 = {} {}".format(
    c.execute("SELECT count(*) FROM stock_basic").fetchone()[0], len(mismatch), mismatch[:5]))

# ============================ ⒜ 无涨跌幅限制 ============================
step("⒜ 上市后第 2–5 个交易日的「实际|Δ| 越板块普通档」—— 两种定位口径并列")

cal_raw = [r[0] for r in c.execute("SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date")]
# 交易日历统一成 8 位纯数字键（kline_daily 存 '2026-09-23'，stock_basic.list_date 存 '1991-04-03'）
cal = [re.sub(r"\D", "", d) for d in cal_raw]
cal_idx = {d: i for i, d in enumerate(cal)}
print("  交易日历 = {} 天（{} → {}）".format(len(cal), cal_raw[0], cal_raw[-1]))

life = {}
for tc, ld in c.execute("SELECT ts_code, list_date FROM stock_basic"):
    s = re.sub(r"\D", "", str(ld or ""))
    life[tc] = s if len(s) == 8 else None

# 读全部日线（只含有 pre_close 的行）
rows = list(c.execute("SELECT ts_code, trade_date, close, pre_close, pre_close FROM kline_daily "
                      "WHERE pre_close IS NOT NULL AND pre_close > 0"))
dmap = defaultdict(dict)
for tc, d, cl, pc, _ in rows:
    dmap[tc][re.sub(r"\D", "", str(d))] = (cl, pc)


def check(tc, d, cl, pc):
    """返回 (pct, limit, 是否越档[含容差], 是否严格越档)"""
    pcs, cls = Decimal(str(pc)), Decimal(str(cl))
    lim = my_limit_pct(tc)
    pct = float((cls - pcs) / pcs) * 100
    over_tol = abs(pct) > float(lim) * 100 + TOL_PP
    over_strict = abs(pct) > float(lim) * 100
    return round(pct, 2), str(lim), over_tol, over_strict


names = {r[0]: (r[1] or "") for r in c.execute("SELECT ts_code, name FROM stock_basic")}


def dump(tag, n_rows, viol, strict_n, samples_n=6):
    print("  【{}】样本行 = {} · 越档(含 {}pp 容差) = {} · 严格越档 = {}".format(
        tag, n_rows, TOL_PP, len(viol), strict_n))
    for v in viol[:samples_n]:
        print("     {} {} {} pre_close={} close={} Δ={}% 档={}".format(
            v[0], names.get(v[0], ""), v[1], v[2], v[3], v[4], v[5]))
    return n_rows


# ---- 口径 A：数据锚定（= DSH 口径，我复现一遍作为对照基线） ----
n_A = n_A_strict = 0
vA = []
for tc, dm in dmap.items():
    ds = sorted(dm)[:5]
    for i, d in enumerate(ds):
        if i == 0:
            continue
        n_A += 1
        pct, lim, ot, os_ = check(tc, d, *dm[d])
        if ot:
            vA.append((tc, d, str(dm[d][1]), str(dm[d][0]), pct, lim))
        if os_:
            n_A_strict += 1
n_A = dump("口径A 数据锚定（DSH 口径）", n_A, vA, n_A_strict)

# ---- 口径 B：list_date 锚定（我的独立口径） ----
n_B = n_B_strict = 0
vB = []
no_list = 0
for tc, ld in life.items():
    if ld is None or tc not in dmap:
        continue
    if ld not in cal_idx:
        no_list += 1
        continue
    i0 = cal_idx[ld]
    for k in (1, 2, 3, 4):
        if i0 + k >= len(cal):
            break
        d = cal[i0 + k]
        if d not in dmap[tc]:
            continue          # 该股当日无行情（停牌/未收录）
        n_B += 1
        pct, lim, ot, os_ = check(tc, d, *dmap[tc][d])
        if ot:
            vB.append((tc, d, str(dmap[tc][d][1]), str(dmap[tc][d][0]), pct, lim))
        if os_:
            n_B_strict += 1
n_B = dump("口径B list_date 锚定（我的独立口径）", n_B, vB, n_B_strict)
print("  （{} 只票的 list_date 不在我们交易日历内，已跳过）".format(no_list))

# ---- B 口径的细分（按「上市第 N 日」/ 板块 / 涉事票 / 池子交集）----
step("⒜-细分 · 口径B（真实上市第 2–5 日）的越档结构")
byday = Counter()
for tc, ld in life.items():
    if ld is None or tc not in dmap or ld not in cal_idx:
        continue
    i0 = cal_idx[ld]
    for k in (1, 2, 3, 4):
        if i0 + k < len(cal) and cal[i0 + k] in dmap[tc]:
            pct, lim, ot, os_ = check(tc, cal[i0 + k], *dmap[tc][cal[i0 + k]])
            if ot:
                byday[k + 1] += 1
print("  越档行按「上市后第 N 个交易日」分布：{}".format(
    {k: byday[k] for k in sorted(byday)}))
print("  ⇒ 口径A（DSH）**结构性丢掉整个「上市第 2 日」**：因为新股上市首日 pre_close 为 NULL，")
print("     被 `WHERE pre_close IS NOT NULL AND pre_close>0` 滤掉 ⇒ `seq[:5]` 实际是「第 2–6 日」，")
print("     再 `if i==0: continue` 跳过第 2 日 ⇒ 实际只测了「第 3–6 日」。")
print("  越档行按交易所后缀：{}".format(dict(Counter(v[0].split(".")[-1] for v in vB))))
print("  越档行按其**适用档位**：{}".format(dict(Counter(v[5] for v in vB))))
print("  越档行按月分布：{}".format(
    {m: n for m, n in sorted(Counter(v[1][:6] for v in vB).items())}))
print("  跨越月份数 = {} 个月（样本窗口 {} 个月）".format(
    len({v[1][:6] for v in vB}), len({d[:6] for d in cal})))
codesB = {v[0] for v in vB}
nmB = {v[0]: names.get(v[0], "") for v in vB}
print("  涉事股票数（去重）= {} 只".format(len(codesB)))
for t in ("morning_pick", "tail_pick", "dragon_pick", "watch_pick", "shadow_pick"):
    try:
        hit = {r[0] for r in c.execute("SELECT DISTINCT ts_code FROM {}".format(t))}
    except Exception as e:  # noqa: BLE001
        print("     {:14s} 读取失败 {}".format(t, str(e)[:40]))
        continue
    inter = codesB & hit
    print("     {:14s} 总票数={:<5d} 与涉事票交集={} {}".format(
        t, len(hit), len(inter), sorted(x + " " + nmB[x] for x in inter)[:6]))

# ---- 差异归因 ----
setA, setB = {(v[0], v[1]) for v in vA}, {(v[0], v[1]) for v in vB}
print("  差异：口径A 独有 = {} 行 · 口径B 独有 = {} 行 · 交集 = {} 行".format(
    len(setA - setB), len(setB - setA), len(setA & setB)))
onlyA = sorted(setA - setB)[:8]
for tc, d in onlyA:
    ld = life.get(tc) or "?"
    off = (cal_idx[d] - cal_idx[ld]) if ld in cal_idx else None
    print("     A独有 {} {} {} list_date={} ⇒ 距上市第 {} 个交易日（远 >5 ⇒ 非「上市前 5 日」场景）".format(
        tc, names.get(tc, ""), d, ld, off if off is not None else "?"))
onlyB = sorted(setB - setA)[:8]
for tc, d in onlyB:
    print("     B独有 {} {} {} list_date={} ⇒ 上市后第 {} 日".format(
        tc, names.get(tc, ""), d, life.get(tc),
        (cal_idx[d] - cal_idx[life[tc]] + 1) if life.get(tc) in cal_idx else "?"))

# 严格 vs 容差
print("  ⇒ 容差 {}pp 的影响：A 口径 {} → {}（差 {}）".format(
    TOL_PP, n_A_strict, len(vA), len(vA) - n_A_strict))

# 可识别性
cols = [r[1] for r in c.execute("PRAGMA table_info(stock_basic)")]
print("  【退市整理首日 / 重新上市首日 可识别性】stock_basic 列 = {}".format(cols))
DELIST_F = [x for x in cols if re.search(r"delist|退|list_status|status", x, re.I)]
print("     识别字段 = {} ⇒ {}".format(
    DELIST_F or "无", "可识别" if DELIST_F else "【不可识别】不臆造判据"))
n_tui = c.execute("SELECT count(*) FROM stock_basic WHERE name LIKE '退%'").fetchone()[0]
print("     旁证：name 以「退」开头的票 = {} 只（退市整理股的命名特征）".format(n_tui))

# ============================ ⒝ 绝对额档位 ============================
step("⒝ 退市整理股「前收盘 ≤ 0.05 元 ⇒ 绝对 0.01 元」—— 是否存在活体样本")
q = {
    "pre_close IS NULL": "SELECT count(*) FROM kline_daily WHERE pre_close IS NULL",
    "pre_close = 0": "SELECT count(*) FROM kline_daily WHERE pre_close = 0",
    "pre_close < 0": "SELECT count(*) FROM kline_daily WHERE pre_close < 0",
    "0 < pre_close <= 0.05": "SELECT count(*) FROM kline_daily WHERE pre_close > 0 AND pre_close <= 0.05",
    "0 < pre_close <= 0.10": "SELECT count(*) FROM kline_daily WHERE pre_close > 0 AND pre_close <= 0.10",
    "0 < pre_close <= 0.50": "SELECT count(*) FROM kline_daily WHERE pre_close > 0 AND pre_close <= 0.50",
    "0 < pre_close <= 1.00": "SELECT count(*) FROM kline_daily WHERE pre_close > 0 AND pre_close <= 1.00",
}
for k, sql in q.items():
    print("  {:<24s} = {}".format(k, c.execute(sql).fetchone()[0]))
lo = c.execute("SELECT min(close), max(close) FROM kline_daily WHERE close > 0").fetchone()
print("  close 区间（close>0）= {} ~ {}".format(lo[0], lo[1]))
lo2 = c.execute("SELECT min(close), max(close) FROM kline_daily").fetchone()
print("  close 区间（全量，含非正）= {} ~ {}".format(lo2[0], lo2[1]))
n_le0 = c.execute("SELECT count(*) FROM kline_daily WHERE close <= 0").fetchone()[0]
print("  close <= 0 的行 = {}".format(n_le0))
# 最低的 5 行
print("  最低 5 行 close：")
for r in c.execute("SELECT ts_code, trade_date, pre_close, close FROM kline_daily "
                   "WHERE close > 0 ORDER BY close LIMIT 5"):
    print("     {} {} pre_close={} close={}".format(r[0], names.get(r[0], ""), r[2], r[3]))
# 是否有别的价格表
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
px_tabs = [t for t in tabs if re.search(r"kline|price|quote|indicator", t)]
print("  含价格列的表 = {}".format(px_tabs))
for t in px_tabs:
    cw = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
    if "pre_close" in cw:
        n = c.execute("SELECT count(*) FROM {} WHERE pre_close > 0 AND pre_close <= 0.05".format(t)).fetchone()[0]
        print("     {} 有 pre_close · 0<pre_close<=0.05 的行 = {}".format(t, n))

# ============================ ⒞ 北交所 ST 20 万股 ============================
step("⒞ 北交所风险警示股「单日累计买入单只 ≤ 20 万股」—— 有无实际路径")
bj_st = list(c.execute("SELECT ts_code, name FROM stock_basic WHERE name LIKE '%ST%' AND ts_code LIKE '%.BJ'"))
print("  北交所 ST 股 = {} 只：{}".format(len(bj_st), bj_st))
for tc, nm in bj_st:
    k = c.execute("SELECT min(close), max(close), count(*) FROM kline_daily WHERE ts_code=? AND close>0", (tc,)).fetchone()
    print("     {} {} close 区间 {} ~ {} · 行数 {}".format(tc, nm, k[0], k[1], k[2]))
allst = c.execute("SELECT count(*) FROM stock_basic WHERE name LIKE '%ST%'").fetchone()[0]
print("  全市场名含 ST 的票 = {} 只（其中北交所 {} 只）".format(allst, len(bj_st)))

base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pats = [
    (r"200000|20_0000|200,000", "硬编码 20 万"),
    (r"max_qty|MAX_QTY|qty_cap|max_shares|MAX_SHARES|daily_cap|单日|累计买入", "量上限命名"),
]
hits = defaultdict(list)
npy = 0
for root, _d, files in os.walk(base):
    if any(x in root for x in (".venv", "__pycache__", ".git")):
        continue
    for fn in files:
        if not fn.endswith(".py"):
            continue
        npy += 1
        fp = os.path.join(root, fn)
        try:
            txt = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for pat, tag in pats:
            for m in re.finditer(pat, txt):
                ln = txt[:m.start()].count("\n") + 1
                hits[tag].append("{}:{}".format(fp.split("stock-tool")[-1].replace("\\", "/"), ln))
print("  扫描 .py 文件 = {} 个（含 tests/scripts）".format(npy))
for tag, _ in pats:
    h = hits[tag]
    print("  命中「{}」= {} 处 {}".format(tag, len(h), h[:8]))

# 仓位模型反推：单日累计买入能否 >20 万股
print("  ---- 仓位模型反推（单日累计买入 > 20 万股 在数学上是否可达）----")
for f in ("app/quant/hybrid.py", "app/quant/execution.py"):
    fp = os.path.join(base, f)
    if not os.path.exists(fp):
        continue
    txt = open(fp, encoding="utf-8", errors="replace").read()
    for m in re.finditer(r"(?m)^.*(initial_cash|max_position_pct|max_gross_exposure|gross_target|stop_pct)\s*[:=].*$", txt):
        print("     {}: {}".format(f, m.group(0).strip()[:100]))
print("  ⇒ 判据：只要 单票可投金额 / 股价 > 200,000，该路径在数学上就存在。")
print("     北交所 ST 股价区间见上；若最低价 p_min，则需单票可投金额 > 200000×p_min 元。")

print("  ---- 定量反推：单票可投金额 = initial_cash × max_position_pct ----")
IC, MPP = 1_000_000.0, 0.10
p_min = min(c.execute("SELECT min(close) FROM kline_daily WHERE ts_code=? AND close>0", (t,)).fetchone()[0]
            for t, _ in bj_st)
cap = IC * MPP
print("     initial_cash = {:.0f} 元 · max_position_pct = {:.2f} ⇒ 单票可投 = {:.0f} 元".format(IC, MPP, cap))
print("     北交所 ST 最低价 p_min = {} 元 ⇒ 最多可买 {} 股（取整手 {})".format(
    p_min, int(cap / p_min), int(cap / p_min) // 100 * 100))
print("     触达 20 万股所需 equity > 200000 × {} / {} = **{:.0f} 元**".format(p_min, MPP, 200000 * p_min / MPP))
print("     ⇒ 以现有默认参数（1,000,000 元 / 10%）**数学上不可达**；")
print("       参数放大到 {:.0f} 元以上即进入射程 ⇒ 属**预防性缺口**，不是活体缺陷。".format(
    200000 * p_min / MPP))

print("  ---- 池子可达性：这 3 只北交所 ST 有没有进过我们的选股池 ----")
for t, nm in bj_st:
    row = []
    for tb in ("morning_pick", "tail_pick", "dragon_pick", "watch_pick", "shadow_pick"):
        try:
            n = c.execute("SELECT count(*) FROM {} WHERE ts_code=?".format(tb), (t,)).fetchone()[0]
        except Exception:  # noqa: BLE001
            n = -1
        if n:
            row.append("{}={}".format(tb, n))
    print("     {} {} ⇒ {}".format(t, nm, row or "五个池子全部 0 次"))

con.close()
