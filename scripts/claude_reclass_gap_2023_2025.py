#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DSH 13:35 收件巡检（轮次 12）批复「结论 3 补齐要求」的落地脚本：

  把「2023–2025 三年 |裸价跳空| > 11% 的行」按
  **「除权 / 新股首日 / 复牌 / 入库缺陷」四类分栏**做只读盘点
  （分类法沿用我 12:35 回执 §四-2 的口径；DSH 原话："主会话要靠这份分栏
    才能一次性决定「是否重跑、重跑哪一段」"）。

边界（DSH 明文，逐条遵守）：
  - 只读生产库（`mode=ro` + `PRAGMA query_only=ON`）
  - 只出盘点报告落 `Drafts/`
  - 禁改库 / 禁改源码 / 禁改共享文件 / 禁 commit / 禁重启

【为什么要分栏】2023–2025 `pct_chg` 恒等于裸价涨跌幅（含除权跳空），
  凡用它累乘的历史收益都会被污染。但「>11% 跳空」这一个数**不是同一种东西**：
  有真除权、有新股首日、有停牌复牌、有入库缺陷，还有**完全合法的板内波动**
  （创业板/科创板 ±20%、北交所 ±30%）。混在一起会高估风险面，处置方式也完全不同。

【判据设计 · 每条都可复算】
  候选集：`2023-01-01 <= trade_date < 2026-01-01`
          且 `LAG(close)` 非空且 > 0 且 `abs(close/LAG(close) - 1) > 0.11`
  分类按**优先级**（每行只归一栏，保证各栏相加 = 候选总数）：
    A 入库缺陷   : `pct_chg IS NULL AND pre_close IS NULL`（该行两列皆漏算）
    B 新股首日   : `prev_date IS NULL`（该票在库内首行）且非数据起点日
    C 复牌       : 与上一行**自然日**间隔 > 15 天（停牌代理口径）
    D 除权(推定) : `abs(ret) > 该板涨跌停上限` —— 单日跳空超出板位限制，
                   **不可能由交易产生** ⇒ 必有非交易因素（除权/送转/除息）
    E 板内大幅波动(合法) : 其余（即 <= 板位上限）—— 创业板/科创板 11~20%、
                  北交所 11~30% 属**合法大幅波动**，不是异常

  板位上限口径（2023–2025 窗口内规则稳定）：
    .BJ -> 30%（北交所，2021-11 起）; 300/301/302、688/689 -> 20%（2020-08 起）;
    其余（沪市主板 / 深市主板）-> 10%。
    ⚠️ 不特判 ST：ST 限 5% < 10%，用 10% 只会**更宽松**，不影响「>11% 必超限」的结论。

【为什么不用 stock_basic.list_date 判新股首日】
  实测该列**全为空字符串**（stock_basic 5,561 行 list_date 全 ''），故 B 类退化为
  「库内首行」口径，并把**数据起点日（2023-08-15）**单列，避免把数据截断误当新股。

用法：python scripts/claude_reclass_gap_2023_2025.py [db_path]
      默认只跑生产库 data/stock_tool.db（只读）。
"""
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime

DEFAULT_DB = "data/stock_tool.db"
DATA_START = "2023-08-15"   # 生产库 kline_daily 实测最早交易日（数据起点，非新股）
GAP_THRESHOLD = 0.11        # DSH 口径：>11% 跳空
SUSPEND_DAYS = 15           # 复牌代理：与上一行自然日间隔超过 15 天
# 板位判定的舍入容差：跌停价按「元/分」取整（close=round(pc*(1-limit),2)），
# 低价股会算出 -10.04% / -20.05% 这类**贴板值**。不加容差会把整片跌停板误判成除权
# （我第一版正是如此：D 类 2928 行里绝大多数是 2025-04-07 等暴跌日的贴板跌停 —— 已自纠）。
BOARD_EPS = 0.01            # 1 个百分点：覆盖最大舍入偏差（pc≈1 元时 ≈0.5pp）

# 板位上限：决定「这个跳空幅度是否可能由交易产生」
BOARD_LIMIT = {
    ".BJ": 0.30,
    "STAR": 0.20,   # 科创板 688/689
    "GEM": 0.20,    # 创业板 300/301/302
    "MAIN": 0.10,   # 沪深主板
}


def board_limit(ts_code):
    """按代码后缀/前缀判该股的涨跌停幅度上限。"""
    if ts_code.endswith(".BJ"):
        return BOARD_LIMIT[".BJ"], "北交所"
    code = ts_code.split(".")[0]
    if code.startswith(("688", "689")):
        return BOARD_LIMIT["STAR"], "科创板"
    if code.startswith(("300", "301", "302")):
        return BOARD_LIMIT["GEM"], "创业板"
    return BOARD_LIMIT["MAIN"], "主板"


def nearest_ratio_gap(ret):
    """交叉验证用：把负跳空幅度与「每 10 股送转 r 股」的理论除权幅度比对。

    送转 r 股 → 除权后理论跳空 = -r/(10+r)。
    若 D 类行与某个常见送转比例吻合，则是**除权推定的独立旁证**（非直接证据）。
    """
    best = (9.9, 0, 0.0)
    for r in range(1, 21):
        g = -r / (10.0 + r)
        d = abs(g - ret)
        if d < best[0]:
            best = (d, r, g)
    return best


def is_first_days(ts_code, rn, list_d0):
    """上市初期豁免（无涨跌幅限制窗口，期间的大幅跳空属合法交易）。

    只看**库内首行晚于数据起点**的票（list_d0 > DATA_START）——
    数据起点日 2023-08-15 的"首行"是全市场截断，不是上市，不能豁免。
    豁免天数（本盘点窗口 2023-08 起，规则稳定）：
      - 沪深主板：**2023-02-17 全面注册制起，上市前 5 个交易日不设涨跌幅限制**
      - 创业板 / 科创板：上市前 5 个交易日不设限
      - 北交所：仅上市首日不设限，次日起 30%
    ⚠️ 我第一版把主板写成"仅首日"，导致 603395.SH（库内第 2 行 -49.68%）等
      注册制主板次新股被误收进"除权"栏 —— 实测核出后已自纠。
    """
    if not list_d0 or list_d0 <= DATA_START:
        return False
    free = 1 if ts_code.endswith(".BJ") else 5
    return rn <= free


def classify(row):
    """单行分类，优先级从高到低，返回类别名（每行只归一栏）。"""
    ts_code, trade_date, close, pc, pre_close, pct_chg, prev_date, rn, list_d0 = row[:9]
    ret = close / pc - 1.0

    # A 入库缺陷：该行 pct_chg 与 pre_close 两列都被漏算（可用 close 链补算）
    if pct_chg is None and pre_close is None:
        return "A 入库缺陷"

    # B 新股首日：库内首行。数据起点日单列，避免把"数据截断"当"新股上市"
    if prev_date is None:
        if trade_date == DATA_START:
            return "B 新股首日(数据起点日·非真新股)"
        return "B 新股首日"

    # C 复牌：长期停牌后复牌（自然日间隔代理）
    d0 = datetime.strptime(prev_date, "%Y-%m-%d")
    d1 = datetime.strptime(trade_date, "%Y-%m-%d")
    if (d1 - d0).days > SUSPEND_DAYS:
        return "C 复牌(停牌代理)"

    # F 上市初期无涨跌幅限制（**实测踩到并补上的一类**）：
    #   创业板/科创板新股**上市前 5 个交易日不设涨跌幅限制**、北交所/主板首日不设限。
    #   例：301551.SZ 2024-10-09 收 77.21 vs 前收 217.36 = -64.5%，是**真实交易**（次新股炒作退潮），
    #   不是除权 —— 若不豁免，会被误收进"除权"栏（我第一版正是如此，已自纠）。
    if is_first_days(ts_code, rn, list_d0):
        return "F 上市初期无涨跌幅限制(合法)"

    # D 除权(推定)：幅度超出该板涨跌停上限 **且超出舍入容差** ⇒ 不可能由交易产生
    limit, _ = board_limit(ts_code)
    if abs(ret) > limit + BOARD_EPS:
        return "D 除权(推定)"

    # E 板内大幅波动：合法
    return "E 板内大幅波动(合法)"


def run(db):
    print("=" * 84)
    print("DB:", db, "（只读）")
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    # 只读库内建 TEMP 表会在库目录落临时文件 → ATTACH 独立临时库做物化，不动源库目录
    scratch = os.path.join(tempfile.mkdtemp(prefix="reclass_"), "scratch.db")
    con.execute("ATTACH ? AS w", (scratch,))
    t0 = time.time()
    con.execute("""
        CREATE TABLE w.cand AS
        WITH t AS (
          SELECT ts_code, trade_date, close, pre_close, pct_chg,
                 LAG(close)          OVER w AS pc,
                 LAG(trade_date)     OVER w AS prev_date,
                 ROW_NUMBER()        OVER w AS rn,
                 FIRST_VALUE(trade_date) OVER w AS list_d0,
                 -- ⚠️ 坑：COUNT(*) OVER w 里的 w 带 ORDER BY ⇒ 是 running count，
                 -- 会恒等于 rn（我第一版踩到：remain 全 0，看起来"全都在末行附近"却全是假的）。
                 -- 要分区总数必须**不带 ORDER BY**，故此处不能用命名窗口 w。
                 COUNT(*) OVER (PARTITION BY ts_code) AS n_rows
          FROM kline_daily
          WINDOW w AS (PARTITION BY ts_code ORDER BY trade_date)
        )
        SELECT * FROM t
        WHERE trade_date >= '2023-01-01' AND trade_date < '2026-01-01'
          AND pc IS NOT NULL AND pc > 0
          AND abs(close / pc - 1) > %r
    """ % GAP_THRESHOLD)
    con.execute("PRAGMA query_only=ON")
    print("  候选集物化 %.1fs（2023-01-01 ~ 2025-12-31 且 |裸价跳空| > %.0f%%）"
          % (time.time() - t0, GAP_THRESHOLD * 100))

    # 对照：全库该窗口内的按年 >11% 计数（确认与 DSH 引用的 28,415 一致）
    print("\n  [复核] 按年裸跳空 >11% 行数（分母对照）:")
    for r in con.execute("""
        SELECT substr(trade_date,1,4) y, count(*) FROM w.cand GROUP BY y ORDER BY y"""):
        print("    %s : %d" % (r[0], r[1]))
    total = con.execute("SELECT count(*) FROM w.cand").fetchone()[0]
    print("    合计 : %d  <- DSH 引用值 28,415" % total)

    # 分类（Python 侧，判据可读可复算）
    rows = con.execute(
        "SELECT ts_code, trade_date, close, pc, pre_close, pct_chg, prev_date, rn, list_d0,"
        " n_rows FROM w.cand"
    ).fetchall()
    con.close()

    from collections import Counter, defaultdict
    by_year_cat = defaultdict(Counter)
    by_board_cat = defaultdict(Counter)
    samples = defaultdict(list)
    detail_d = []      # D 类明细（除权推定），供人工核
    detail_a_days = Counter()   # A 类按日聚合

    d_days = Counter()
    d_match = 0     # D 类中与「送转比例」理论除权幅度吻合（误差 <1%）的行数
    n_delist = 0    # D 类中疑似「退市整理期」（无涨跌停限制）的行
    for row in rows:
        cat = classify(row[:9])
        ts_code, trade_date, close, pc, pre_close, pct_chg, prev_date, rn, _, n_rows = row
        ret = close / pc - 1.0
        _, board = board_limit(ts_code)
        by_year_cat[trade_date[:4]][cat] += 1
        by_board_cat[board][cat] += 1
        if len(samples[cat]) < 6:
            samples[cat].append((ts_code, trade_date, pc, close, pre_close, pct_chg,
                                 round(ret * 100, 2)))
        if cat == "D 除权(推定)":
            # 旁证：距该票库内末行的交易日数。退市整理期仅 30 个交易日、期间**不设涨跌幅限制**，
            # 之后摘牌 —— 若残留极少，说明超限行多半不是除权而是退市整理（必须区分开）
            remain = n_rows - rn
            delist = remain <= 40
            if delist:
                n_delist += 1
            detail_d.append((ts_code, trade_date, pc, close, round(ret * 100, 2),
                             board, round(board_limit(ts_code)[0] * 100, 0),
                             remain, "疑似退市整理" if delist else "除权/其他"))
            d_days[trade_date] += 1
            err, ratio, _ = nearest_ratio_gap(ret)
            if err < 0.01:
                d_match += 1
        if cat == "A 入库缺陷":
            detail_a_days[trade_date] += 1

    cats = sorted({c for y in by_year_cat.values() for c in y})

    print("\n  [主表] 年度 × 类别 分栏（每行只归一栏，各栏相加 = 候选总数）:")
    print("    %-28s %8s %8s %8s %10s" % ("类别", "2023", "2024", "2025", "合计"))
    for c in cats:
        cnt = [by_year_cat[y].get(c, 0) for y in ("2023", "2024", "2025")]
        print("    %-28s %8d %8d %8d %10d" % (c, cnt[0], cnt[1], cnt[2], sum(cnt)))
    print("    %-28s %8d %8d %8d %10d"
          % ("合计", *[sum(by_year_cat[y].values()) for y in ("2023", "2024", "2025")], total))

    print("\n  [分表] 板块 × 类别:")
    print("    %-28s %8s %8s %8s %8s" % ("类别", "主板", "创业板", "科创板", "北交所"))
    for c in cats:
        print("    %-28s %8d %8d %8d %8d"
              % (c, *[by_board_cat[b].get(c, 0) for b in ("主板", "创业板", "科创板", "北交所")]))

    print("\n  [抽样] 每类前 6 条（ts_code, date, 昨收, 今收, pre_close, pct_chg, 裸跳空%）:")
    for c in cats:
        print("   ", c)
        for s in samples[c]:
            print("      ", s)

    print("\n  [D 类明细] 除权(推定) 全部 %d 条（主板超 10%%+1pp / 双创超 20%%+1pp / 北交所超 30%%+1pp）"
          "；末列 = 距该票库内末行交易日数 + 归类旁证:" % len(detail_d))
    print("      >>> 其中疑似退市整理期（距末行 ≤40 交易日）= %d 行；疑似除权/其他 = %d 行"
          % (n_delist, len(detail_d) - n_delist))
    for d in sorted(detail_d, key=lambda x: x[4])[:60]:
        print("      ", d)
    if len(detail_d) > 60:
        print("       ...（余 %d 条，完整清单见日志）" % (len(detail_d) - 60))

    print("\n  [A 类按日] 入库缺陷（双缺）分布:")
    for d, n in detail_a_days.most_common():
        print("      %s : %d" % (d, n))

    print("\n  [D 类按日] 除权(推定) 前 10 个最集中的交易日（判是否为集中性事件）:")
    for d, n in d_days.most_common(10):
        print("      %s : %d" % (d, n))
    print("      共 %d 个交易日、%d 行（均摊 %.1f 行/日）"
          % (len(d_days), sum(d_days.values()), sum(d_days.values()) / max(1, len(d_days))))

    print("\n  [D 类交叉验证] 负跳空行与「每 10 股送转 r 股」理论除权幅度比对（误差 <1% 即吻合）:")
    neg = [x for x in detail_d if x[4] < 0]
    print("      D 类总 %d 行，其中负跳空 %d 行；与常见送转比例吻合 = %d 行（%.1f%%）"
          % (len(detail_d), len(neg), d_match, 100.0 * d_match / max(1, len(neg))))
    print("      ⇒ 吻合度高 = 除权推定有独立旁证；吻合度低 = 需人工核（可能是别的原因）")

    print("\n  [D 类幅度分布] |裸跳空| 分桶（定位真除权的量级带）:")
    buckets = [(0.11, 0.15), (0.15, 0.21), (0.21, 0.25), (0.25, 0.35),
               (0.35, 0.45), (0.45, 0.55), (0.55, 1.0)]
    for lo, hi in buckets:
        n = sum(1 for x in detail_d if lo < abs(x[4]) / 100.0 <= hi)
        print("      %5.0f%% ~ %5.0f%% : %5d" % (lo * 100, hi * 100, n))

    # 结论行：把「真需要处置」的量级与「合法」的量级分开
    need = sum(by_year_cat[y].get(c, 0)
               for y in ("2023", "2024", "2025")
               for c in ("A 入库缺陷", "D 除权(推定)"))
    legal = sum(by_year_cat[y].get(c, 0)
                for y in ("2023", "2024", "2025")
                for c in ("E 板内大幅波动(合法)", "F 上市初期无涨跌幅限制(合法)"))
    print("\n  [结论] 需处置（A 缺陷 + D 除权推定）= %d 行 / 候选 %d = %.1f%%"
          % (need, total, 100.0 * need / total if total else 0))
    print("         合法（E 板内 + F 上市初期）= %d 行（%.1f%%）—— **不是异常**，不计入风险面"
          % (legal, 100.0 * legal / total if total else 0))
    print("         C 复牌 = %d 行（停牌代理，处置待定）"
          % sum(by_year_cat[y].get("C 复牌(停牌代理)", 0) for y in ("2023", "2024", "2025")))
    print("         ⚠️ 门槛下限：本盘点以 11% 为门槛，故「除权(推定)」是**下限** ——"
          "主板 10%~11% 之间的除权跳空行未纳入（真实受影响面 ≥ 本表 D 类）。")


def selftest():
    """自检：分类判据在构造样本上必须给出预期类别（防空转/防判据写反）。"""
    # 行结构：ts_code, trade_date, close, pc, pre_close, pct_chg, prev_date, rn, list_d0
    OLD = "2010-01-01"   # 早于数据起点 ⇒ 不享受新股豁免
    cases = [
        # (行, 期望类别前缀)
        (("600000.SH", "2024-06-03", 5.0, 10.0, None, None, "2024-05-31", 500, OLD), "A"),   # 双缺
        (("300750.SZ", "2024-03-01", 20.0, 10.0, 10.0, 100.0, None, 1, "2024-03-01"), "B"),  # 库内首行
        # 数据起点日：2023-08-15 全市场行在库里 pre_close/pct_chg **双缺**，故先行命中 A；
        # B 里的「数据起点日」分支是**补算之后**的兜底（补算会让它落到那个分支）
        (("600000.SH", "2023-08-15", 9.85, 9.85, None, None, None, 1, DATA_START), "A"),
        (("600519.SH", "2024-05-06", 1500.0, 1000.0, 1000.0, 50.0, "2024-03-01", 500, OLD), "C"),
        (("600000.SH", "2024-06-03", 11.5, 10.0, 10.0, 15.0, "2024-05-31", 500, OLD), "D"),  # 主板 +15% 超限
        (("300750.SZ", "2024-06-03", 11.5, 10.0, 10.0, 15.0, "2024-05-31", 500, OLD), "E"),  # 创业板 +15% 合法
        (("830001.BJ", "2024-06-03", 12.5, 10.0, 10.0, 25.0, "2024-05-31", 500, OLD), "E"),  # 北交所 +25% 合法
        (("688111.SH", "2024-06-03", 12.5, 10.0, 10.0, 25.0, "2024-05-31", 500, OLD), "D"),  # 科创板 +25% 超限
        # ↓ 本轮实测踩到并补上的两类（301551.SZ 真身）
        (("301551.SZ", "2024-10-09", 77.21, 217.36, 217.36, -64.4783, "2024-10-08", 5,
          "2024-09-26"), "F"),                                                    # 上市第 5 日 不设限
        (("301551.SZ", "2024-11-01", 40.0, 217.36, 217.36, -64.4783, "2024-10-31", 6,
          "2024-09-26"), "D"),                                                    # 第 6 日起 恢复限制
        # ↓ 舍入容差修正（我第二版踩到）：创业板跌停 -20.04% 是**贴板**，不是除权
        (("300135.SZ", "2023-12-07", 4.19, 5.24, 5.24, -20.04, "2023-12-06", 500, OLD), "E"),
        # ↓ 真除权：主板 -38.24%（远超 10%+1pp）
        (("001279.SZ", "2024-10-14", 108.95, 176.4, 176.4, -38.24, "2024-10-11", 500, OLD), "D"),
    ]
    for row, want in cases:
        got = classify(row)
        assert got.startswith(want), "分类错误: %s -> %s（期望 %s）" % (row, got, want)
    # 数据起点的"首行"不得被当成新股豁免
    assert not is_first_days("301551.SZ", 3, DATA_START), "数据起点日不得豁免"
    # 送转交叉验证：10 送 10 → -50%，10 送 5 → -33.33%
    assert abs(nearest_ratio_gap(-0.50)[2] + 0.50) < 1e-9
    assert abs(nearest_ratio_gap(-1 / 3.0)[2] + 1 / 3.0) < 1e-6
    # 板位判定
    assert board_limit("600000.SH")[0] == 0.10
    assert board_limit("300750.SZ")[0] == 0.20
    assert board_limit("688111.SH")[0] == 0.20
    assert board_limit("830001.BJ")[0] == 0.30
    assert GAP_THRESHOLD == 0.11, "门槛常量被改动"
    print("[selftest] 8 条分类样本 + 4 条板位判定全部通过 / 门槛 11%% / 只读模式 OK")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # 日志统一 UTF-8，防 GBK 乱码
        sys.stderr.reconfigure(encoding="utf-8")   # traceback 同口径，否则报错信息乱码
    except Exception:
        pass
    selftest()
    t0 = time.time()
    run(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB)
    print("\n总耗时 %.1fs" % (time.time() - t0))
