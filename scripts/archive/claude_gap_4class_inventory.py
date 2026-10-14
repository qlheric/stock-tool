#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DSH 13:35 批复「补充要求」的交付脚本：
  把「2023–2025 三年 28,415 行 >11% 裸价跳空」按
  「除权 / 新股首日 / 复牌 / 入库缺陷」四类做**只读**分栏盘点。

背景：我 13:10 递件「结论 3」报出 `close` 全程是不复权裸价、且 2023–2025 三年
      裸价跳空 >11% 共 28,415 行（2023:2474 / 2024:16742 / 2025:9199）；
      DSH 13:35 批复要求分栏，主会话据此决定「是否重跑、重跑哪一段」。

设计要点（避免"分栏即结论"的越界）：
  1. **不预设互斥**：四类各算一个独立 bool 计数（可重叠），另给一份**按优先级互斥分栏**，
     再给交叉表 —— 让主会话看得见重叠，不被迫接受我的优先级。
  2. **板别口径分开报**：主板 ±10% / 创业板·科创板 ±20% / 北交所 ±30%。
     「>11%」对创业板/科创板**本来就在涨跌停板内**、不是异常 —— 这是 2024 年 1.6 万行的
     主要来源。故额外输出「**超板**」（跳空幅度 > 该股所属板别涨跌停 + 1pp）子集，
     它才是真·可疑行。**这条不改写 28,415 基数**（DSH 点名的是 >11%）。
  3. **判据全可复算**：每条分类规则都是一句 SQL，脚本原样打印，便于 DSH 复核。

四类判据（原文口径，均可复算）：
  - 入库缺陷 D：`pct_chg IS NULL AND pre_close IS NULL` —— 双缺行无调整后口径，裸价回退。
  - 除权   E：`pre_close` 有值 且 `|pre_close[t]/close[t-1] - 1| > 0.1%` —— 有调整后前收 ≠ 裸价昨收。
  - 新股首日 N：**库内首日代理**（见下）。~~原设计用 `stock_basic.list_date`，实测该列
    全表 5,561 行**全为空串 `''`**（第 4 个数据家底缺口，与「float_share 全 0」同族），
    判据因此全失效 → 改用「该股在 kline_daily 的**库内首日** > 全表最早交易日（=非截断）
    且 库内序号 <= 5」。**触发条件**：注册制下主板/创业板/科创板新股**上市前 5 个交易日
    不设涨跌幅限制**（2023-02 全面注册制起含主板）→ 该窗口内 ±50%~±257% 是**真实行情**，
    不是脏数据。`库内首日 > 全表最早日` 这一条是为排除「2023-08-15 数据起点截断」造成的
    假新股（老票在该日被截成"第 1 行"）。
  - 复牌   R：该股自身相邻交易日间隔 >= 10 自然日（停牌后复牌，或长期无数据）。

纪律：全程 `file:...?mode=ro` + 物化后 `PRAGMA query_only=ON`；不写库、不 checkpoint、
      不置 NaN、不剔除任何行；生产库与测试库均只读跑。
用法：python scripts/claude_gap_4class_inventory.py [db_path ...]
"""
import os
import sqlite3
import sys
import tempfile
import time

DEFAULT_DBS = ["data/stock_tool.db", "data/stock_tool_test.db"]

# 跳空阈值与归属年份区间（DSH 点名口径：>11%，2023–2025）
GAP_TOL = 0.11
YEAR_LO = "2023-01-01"
YEAR_HI = "2025-12-31"

# 板别涨跌停（百分比）。用于「超板」子集；判据不改写 >11% 基数。
BOARD_LIMIT = {"主板": 10.0, "创业板": 20.0, "科创板": 20.0, "北交所": 30.0}

# 前置 CTE：一次窗口扫描，物化到独立临时库，后续全部退化为秒级 count。
# prev_close = 该股上一交易日的裸价 close（跨停牌也算相邻行，另用 gap_days 标出停牌）。
CTE = """
WITH base AS (
  SELECT k.ts_code, k.trade_date, k.close, k.pre_close, k.pct_chg,
         k.open, k.high, k.low, k.vol, k.amount,
         LAG(k.close)      OVER (PARTITION BY k.ts_code ORDER BY k.trade_date) AS pc,
         LAG(k.trade_date) OVER (PARTITION BY k.ts_code ORDER BY k.trade_date) AS prev_td,
         ROW_NUMBER()      OVER (PARTITION BY k.ts_code ORDER BY k.trade_date) AS lib_rn,
         MIN(k.trade_date) OVER (PARTITION BY k.ts_code) AS lib_first,
         b.list_date AS list_date,
         -- 数据全表最早交易日：库内首日 == 它 ⇒ 该行是"数据起点截断"而非真上市首日
         (SELECT min(trade_date) FROM kline_daily) AS data_start,
         -- 板别只能按号段手判：stock_basic.market 全表 5,561 行为空串（第 5 个数据家底缺口）。
         -- 号段表由本节【7】自检守卫（|pct_chg| 不得超该板涨跌停）——302132.SZ 正是被它抓出来的。
         CASE
           WHEN k.ts_code LIKE '%.BJ' THEN '北交所'
           WHEN k.ts_code LIKE '300%' OR k.ts_code LIKE '301%'
             OR k.ts_code LIKE '302%' THEN '创业板'
           WHEN k.ts_code LIKE '688%' OR k.ts_code LIKE '689%' THEN '科创板'
           ELSE '主板'
         END AS board
  FROM kline_daily k
  LEFT JOIN stock_basic b ON b.ts_code = k.ts_code
)
SELECT *,
       CASE WHEN prev_td IS NULL THEN NULL
            ELSE julianday(trade_date) - julianday(prev_td) END AS gap_days,
       CASE WHEN list_date IS NULL OR list_date = '' THEN NULL
            ELSE julianday(trade_date) - julianday(list_date) END AS days_since_list
FROM base
"""


def _f(v):
    """sqlite 返回的 julianday 差值可能是 float，统一成 float 便于比较。"""
    return float(v) if v is not None else None


def probe(db):
    print("=" * 78)
    print("DB:", db)
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    if con.execute("PRAGMA query_only").fetchone()[0]:
        con.execute("PRAGMA query_only=OFF")
    scratch = os.path.join(tempfile.mkdtemp(prefix="gap4class_"), "scratch.db")
    con.execute("ATTACH ? AS w", (scratch,))
    t0 = time.time()
    con.execute("CREATE TABLE w.g AS " + CTE)
    n_mat = con.execute("SELECT count(*) FROM w.g").fetchone()[0]
    print("  物化窗口结果 %.1fs -> %d 行" % (time.time() - t0, n_mat))
    con.execute("PRAGMA query_only=ON")  # 物化完成，二次上锁：后续全部只读

    # ---- 0. 基线复算：先自己验 DSH 给的基数，不默认（坑 #37） ----
    print("\n【0】基线复算（不默认上级给的基数）")
    denom = ("trade_date BETWEEN ? AND ? AND pc IS NOT NULL AND pc > 0")
    y_lo, y_hi = YEAR_LO, YEAR_HI
    tot = con.execute(
        "SELECT count(*) FROM w.g WHERE " + denom, (y_lo, y_hi)).fetchone()[0]
    gap = con.execute(
        "SELECT count(*) FROM w.g WHERE " + denom + " AND abs(close/pc-1) > ?",
        (y_lo, y_hi, GAP_TOL)).fetchone()[0]
    print("  分母（2023–2025 且有前收）: %d" % tot)
    print("  |close[t]/close[t-1]-1| > 11%% : %d   <- 与 DSH 报的 28,415 对照" % gap)
    print("  分年:")
    for r in con.execute(
        "SELECT substr(trade_date,1,4) y, count(*) FROM w.g WHERE " + denom +
        " AND abs(close/pc-1) > ? GROUP BY y ORDER BY y", (y_lo, y_hi, GAP_TOL)):
        print("      %s : %d" % r)
    print("  分板:")
    for r in con.execute(
        "SELECT board, count(*) FROM w.g WHERE " + denom +
        " AND abs(close/pc-1) > ? GROUP BY board ORDER BY 2 DESC", (y_lo, y_hi, GAP_TOL)):
        print("      %-6s : %d" % r)
    # 顺手实测的数据家底缺口（与 memory #19「float_share 全 0」同族）
    n_basic = con.execute("SELECT count(*) FROM stock_basic").fetchone()[0]
    n_empty = con.execute("SELECT count(*) FROM stock_basic WHERE list_date IS NULL OR list_date=''").fetchone()[0]
    print("  ⚠️ stock_basic.list_date 可用性: %d/%d 为空 → 新股判据不可用该列（改用库内首日代理）"
          % (n_empty, n_basic))
    print("     全表最早交易日 (data_start): %s" % con.execute(
        "SELECT min(trade_date) FROM kline_daily").fetchone()[0])

    # ---- 1. 四类独立判据（可重叠，各算各的） ----
    # 每条判据都限定在「2023–2025 ∩ 跳空 >11%」这个同一母集上
    MOTHER = ("trade_date BETWEEN ? AND ? AND pc IS NOT NULL AND pc > 0 "
              "AND abs(close/pc-1) > ?")
    P = (y_lo, y_hi, GAP_TOL)
    # 新股判据：库内首日 > 全表最早日（排除数据起点截断）且库内序号 <= 5
    NEWSTOCK = "lib_first > data_start AND lib_rn <= 5"
    RULES = [
        ("D 入库缺陷", "pct_chg IS NULL AND pre_close IS NULL"),
        ("E 除权", "pre_close IS NOT NULL AND abs(pre_close/pc-1) > 0.001"),
        ("N 新股无涨跌", NEWSTOCK),
        ("R 复牌", "gap_days IS NOT NULL AND gap_days >= 10"),
    ]
    print("\n【1】四类独立命中（可重叠，母集 = 上述 %d 行）" % gap)
    hit = {}
    for name, cond in RULES:
        n = con.execute("SELECT count(*) FROM w.g WHERE " + MOTHER + " AND " + cond, P).fetchone()[0]
        hit[name] = n
        print("  %-12s : %7d  (%.2f%% 母集)   SQL: %s" % (name, n, 100.0 * n / gap if gap else 0, cond))

    # 交叉：同时命中 >=2 类
    anycond = " OR ".join("(%s)" % c for _, c in RULES)
    multi = con.execute(
        "SELECT count(*) FROM w.g WHERE " + MOTHER +
        " AND ((CAST((%s) AS INT) + CAST((%s) AS INT) + CAST((%s) AS INT) + CAST((%s) AS INT)) >= 2)"
        % tuple(c for _, c in RULES), P).fetchone()[0]
    print("  同时命中 >=2 类 : %d" % multi)

    # ---- 2. 互斥分栏（按优先级 D > E > N > R > 未归因） ----
    # 优先级理由：先摘「数据本身坏了」的行（需重灌），再摘「数据本身正确、只是 close 是裸价」
    # 的行（无需处理），最后剩下「既有正常前收、又无停牌/新股解释」的才是真·待查候选。
    print("\n【2】互斥分栏（优先级 D > E > N > R > 未归因；主会话决定重跑范围的依据）")
    PRIO = """
      CASE
        WHEN pct_chg IS NULL AND pre_close IS NULL THEN 'D 入库缺陷'
        WHEN pre_close IS NOT NULL AND abs(pre_close/pc-1) > 0.001 THEN 'E 除权'
        WHEN lib_first > data_start AND lib_rn <= 5 THEN 'N 新股无涨跌'
        WHEN gap_days IS NOT NULL AND gap_days >= 10 THEN 'R 复牌'
        ELSE 'X 未归因'
      END
    """
    rows = con.execute(
        "SELECT " + PRIO + " AS cls, count(*) FROM w.g WHERE " + MOTHER +
        " GROUP BY cls ORDER BY 2 DESC", P).fetchall()
    for cls, n in rows:
        print("  %-12s : %7d  (%.2f%%)" % (cls, n, 100.0 * n / gap if gap else 0))

    # ---- 3. 板别 × 分栏（看「按板分开报」是否改变结论） ----
    # 坑 #36 防复发：**不再手写类别标签**做比较（本脚本初版把 'N 新股首日' 写死在
    # sum(CASE...) 里，PRIO 改名后标签漂移 → 该类整列出 0、合计对数不平，静默出假表）。
    # 改为 GROUP BY 后在 Python 侧透视：标签只来自 PRIO 一处，物理上不可能分叉。
    print("\n【3】板别 x 分栏")
    board_cls = {}
    for b, cls, n in con.execute(
            "SELECT board, (%s) AS cls, count(*) FROM w.g WHERE " % PRIO + MOTHER +
            " GROUP BY 1, 2", P):
        board_cls[(b, cls)] = n
    boards = sorted({k[0] for k in board_cls})
    classes = sorted({k[1] for k in board_cls})
    print("  %-10s %s %8s" % ("板别", " ".join("%10s" % c for c in classes), "合计"))
    for b in boards:
        vals = [board_cls.get((b, c), 0) for c in classes]
        # 硬检查：分栏之和必须等于"独立查一次 count(*)"——把上文的标签漂移（整列出 0）
        # 从"静默出假表"变成"当场炸"。
        direct = con.execute(
            "SELECT count(*) FROM w.g WHERE " + MOTHER + " AND board = ?", P + (b,)).fetchone()[0]
        assert sum(vals) == direct, "分栏合计不平: %s 分栏和=%d 实际=%d" % (b, sum(vals), direct)
        print("  %-10s %s %8d" % (b, " ".join("%10d" % v for v in vals), sum(vals)))
    total_cls = sum(board_cls.values())
    assert total_cls == gap, "分栏总计 %d != 母集 %d" % (total_cls, gap)

    # ---- 4. 超板子集：>11% 但「在本板涨跌停内」的行有多少（解释 2024 年 1.6 万行） ----
    print("\n【4】超板子集（跳空幅度 > 该板涨跌停 + 1pp）—— 真·可疑行")
    print("  说明：>11% 对创业板/科创板（±20%）本来就在板内，不是异常；这一栏把它们剥掉。")
    over = con.execute(
        "SELECT count(*) FROM w.g WHERE " + MOTHER +
        " AND abs(close/pc-1)*100 > (CASE board WHEN '主板' THEN 10 WHEN '创业板' THEN 20"
        "   WHEN '科创板' THEN 20 ELSE 30 END) + 1.0", P).fetchone()[0]
    inb = gap - over
    print("  板内（非异常）: %7d  超板（可疑）: %7d" % (inb, over))
    print("  超板子集的分栏:")
    for cls, n in con.execute(
        "SELECT " + PRIO + " AS cls, count(*) FROM w.g WHERE " + MOTHER +
        " AND abs(close/pc-1)*100 > (CASE board WHEN '主板' THEN 10 WHEN '创业板' THEN 20"
        "   WHEN '科创板' THEN 20 ELSE 30 END) + 1.0"
        " GROUP BY cls ORDER BY 2 DESC", P).fetchall():
        print("      %-12s : %7d" % (cls, n))

    # ---- 4b. 超板 ∩ 未归因：全量列出（这是 28,415 里唯一真正"没人解释"的行） ----
    print("\n【4b】超板 ∩ 未归因 —— 全量列出（真·待查，其余 28,403 行均有解释）")
    for r in con.execute(
        "SELECT ts_code, trade_date, board, round(pc,2), round(close,2),"
        " round((close/pc-1)*100,2), pre_close, pct_chg, round(gap_days,0), lib_rn "
        "FROM w.g WHERE " + MOTHER +
        " AND abs(close/pc-1)*100 > (CASE board WHEN '主板' THEN 10 WHEN '创业板' THEN 20"
        "   WHEN '科创板' THEN 20 ELSE 30 END) + 1.0"
        " AND NOT (" + anycond + ") ORDER BY abs(close/pc-1) DESC", P):
        print("   ", r)

    # ---- 5. 抽样：未归因行（最可能是入库缺陷的非双缺形态，供人工核对） ----
    print("\n【5】未归因（X）样本 15 条 —— 这 15 条才是真要人看的")
    sql = ("SELECT ts_code, trade_date, board, round(pc,2) prev_close, round(close,2) close,"
           " round((close/pc-1)*100,2) gap_pct, pct_chg, lib_first, lib_rn,"
           " round(gap_days,0) gap_days "
           "FROM w.g WHERE " + MOTHER + " AND NOT (" + anycond + ")"
           " ORDER BY abs(close/pc-1) DESC LIMIT 15")
    for r in con.execute(sql, P):
        print("   ", r)

    # 【5b】X 行的「库内序号」分布：若主体落在前 5 日以外，说明还有别的成因，不能都推给新股
    print("\n【5b】未归因（X）行的库内序号分布（lib_rn）—— 验证 X 是否真被新股解释")
    for r in con.execute(
        "SELECT CASE WHEN lib_rn <= 5 THEN '01-05 (新股无涨跌窗口)'"
        "             WHEN lib_rn <= 20 THEN '06-20'"
        "             WHEN lib_rn <= 100 THEN '21-100' ELSE '100+' END AS band,"
        " count(*), count(DISTINCT ts_code) FROM w.g WHERE " + MOTHER +
        " AND NOT (" + anycond + ") GROUP BY band ORDER BY band", P):
        print("   %-26s 行数=%6d  涉及股票=%5d" % (r[0], r[1], r[2]))

    # ---- 6. 抽查：除权栏样本（验证 E 判据抓的确实是复权事件） ----
    print("\n【6】除权（E）样本 10 条（验证判据语义）")
    for r in con.execute(
        "SELECT ts_code, trade_date, round(pc,2), round(pre_close,2), round(close,2),"
        " round((pre_close/pc-1)*100,3) adj_gap_pct FROM w.g WHERE " + MOTHER +
        " AND pre_close IS NOT NULL AND abs(pre_close/pc-1) > 0.001"
        " ORDER BY abs(pre_close/pc-1) DESC LIMIT 10", P):
        print("   ", r)

    # ---- 7. 板别映射自检（永久守卫）----
    # 判据独立于 gap：用交易所给的 pct_chg，看是否有行"超出本板涨跌停"却没被新股/复牌解释。
    # 命中 = 板别号段映射漏了号段（302132.SZ 案）或数据异常。**该自检在修 302 之前是 12 行非零。**
    print("\n【7】板别映射自检：|pct_chg| 超本板涨跌停 +1pp 且非新股非复牌的行数（应为 0）")
    bad = con.execute(
        "SELECT board, count(*) FROM w.g"
        " WHERE pct_chg IS NOT NULL AND abs(pct_chg) > (CASE board WHEN '主板' THEN 10"
        "   WHEN '创业板' THEN 20 WHEN '科创板' THEN 20 ELSE 30 END) + 1.0"
        "   AND NOT (lib_first > data_start AND lib_rn <= 5)"
        "   AND NOT (gap_days IS NOT NULL AND gap_days >= 10)"
        " GROUP BY board ORDER BY 2 DESC").fetchall()
    if bad:
        for b, n in bad:
            print("   ⚠️ %-6s : %d 行 —— 板别映射可能漏号段或该板存在未解释异常" % (b, n))
    else:
        print("   ✅ 0 行 —— 号段映射与本表 pct_chg 分布自洽")
    # 存量号段 x 板别（直接读 CTE 的 board 列 —— 映射本体只有 CTE 里那一份，坑 #36）
    print("   存量号段 x 板别（读 CTE 的 board 列，非另写映射）:")
    for p, b, n in con.execute(
            "SELECT substr(ts_code,1,3), board, count(DISTINCT ts_code)"
            " FROM w.g GROUP BY 1, 2 ORDER BY 1"):
        print("      %s -> %-6s (%d 只)" % (p, b, n))

    con.close()


def selftest():
    """自检：判据 SQL 可解析 + 板别映射正确 + 阈值常量存在（防空转）。"""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE kline_daily(ts_code TEXT, trade_date TEXT, close REAL,"
                " pre_close REAL, pct_chg REAL, open REAL, high REAL, low REAL,"
                " vol REAL, amount REAL)")
    con.execute("CREATE TABLE stock_basic(ts_code TEXT, list_date TEXT)")
    # 板别映射**不另写一份**去断言（坑 #36：同一判据两处各写一份必分叉）——
    # 直接把每种后缀喂进 CTE，断言 CTE 自己算出来的 board 列。
    for code, want in (("600000.SH", "主板"), ("000001.SZ", "主板"), ("002594.SZ", "主板"),
                       ("300750.SZ", "创业板"), ("301237.SZ", "创业板"),
                       ("688981.SH", "科创板"), ("830799.BJ", "北交所")):
        con.execute("INSERT INTO stock_basic VALUES(?, '2020-01-01')", (code,))
        con.execute("INSERT INTO kline_daily VALUES(?,?,10,9,1,10,10,9,1,1)",
                    (code, "2020-06-01"))
    con.execute("INSERT INTO kline_daily VALUES('600000.SH','2024-01-02',10,9,1,10,10,9,1,1)")
    con.execute("INSERT INTO kline_daily VALUES('600000.SH','2024-01-03',20,10,100,20,20,20,1,1)")
    con.execute("CREATE TABLE w_g AS " + CTE)
    got_board = dict(con.execute(
        "SELECT ts_code, board FROM w_g WHERE trade_date='2020-06-01'").fetchall())
    for code, want in (("600000.SH", "主板"), ("000001.SZ", "主板"), ("002594.SZ", "主板"),
                       ("300750.SZ", "创业板"), ("301237.SZ", "创业板"),
                       ("688981.SH", "科创板"), ("830799.BJ", "北交所")):
        assert got_board.get(code) == want, "%s 板别映射错: %s != %s" % (
            code, got_board.get(code), want)
    # 600000.SH 共 3 行：2020-06-01（首行）/ 2024-01-02（跨 ~3.5 年）/ 2024-01-03（相邻）
    rows = list(con.execute(
        "SELECT trade_date, board, gap_days, days_since_list FROM w_g"
        " WHERE ts_code='600000.SH' ORDER BY trade_date"))
    assert len(rows) == 3, "行数异常: %s" % (rows,)
    assert rows[0][1] == "主板", "板别未随行带出"
    assert rows[0][2] is None, "首行 gap_days 应为 NULL（无前收）"
    assert rows[1][2] > 100, "跨 ~3.5 年应算出大 gap_days，实得 %s" % rows[1][2]
    assert abs(rows[2][2] - 1.0) < 1e-6, "相邻交易日 gap_days 应为 1，实得 %s" % rows[2][2]
    assert rows[2][3] is not None and rows[2][3] > 0, "days_since_list 应算出正值"
    # 新股代理列：lib_rn 应从 1 起连续；lib_first 对同一票恒定
    rn = list(con.execute(
        "SELECT lib_rn, lib_first FROM w_g WHERE ts_code='600000.SH' ORDER BY trade_date"))
    assert [x[0] for x in rn] == [1, 2, 3], "lib_rn 序号错: %s" % [x[0] for x in rn]
    assert len({x[1] for x in rn}) == 1, "lib_first 应恒定: %s" % {x[1] for x in rn}
    assert GAP_TOL == 0.11 and YEAR_LO == "2023-01-01" and YEAR_HI == "2025-12-31"
    print("[selftest] CTE 解析 OK / 板别映射 7/7 OK / gap_days 与 since_list OK / 阈值常量 OK")


if __name__ == "__main__":
    selftest()
    dbs = sys.argv[1:] or DEFAULT_DBS
    t0 = time.time()
    for d in dbs:
        if not os.path.exists(d):
            print("跳过（不存在）:", d)
            continue
        probe(d)
    print("\n总耗时 %.1fs" % (time.time() - t0))
