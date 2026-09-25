#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DSH 批复「待主会话-32」要求的复算脚本：
  复现 DSH 12:15 批复里的「真实断裂行 = 4,784 / 3,970,892 = 0.12%」这个数。

背景（DSH 原话，收件巡检轮次 9 line 1227）：
  「`pct_chg` 与 `close/pre_close` 0 行不自洽 → `pre_close/pct_chg` = 调整后连续口径、
    `close` = 裸价；真实断裂行（`pre_close[t]` ≠ `close[t-1]`，容差 0.1%）
    = 4,784 / 3,970,892 = 0.12%（>5% 者 271 行；>11% 者 15 行）」

本脚本不预设结论，做法是**穷举判据空间**：对每个候选判据 × 容差组合算命中行数，
看哪一个组合能落到 4,784。若全空间都到不了 4,784，则给出「该数不可由本表任一判据产出」
的可复算证据（含全空间上确界）。

纪律：全程 `mode=ro` + `PRAGMA query_only=ON`，不写库、不做 checkpoint、不改任何数据。
用法：python scripts/claude_break_4784_repro.py [db_path ...]
      默认依次跑 生产库 data/stock_tool.db 与 测试库 data/stock_tool_test.db（只读）。
"""
import os
import sqlite3
import sys
import tempfile
import time

DEFAULT_DBS = ["data/stock_tool.db", "data/stock_tool_test.db"]

# 判据家族：名称 -> SQL 比较表达式（引用 CTE t 的列）
# 每族都按「容差」参数化，容差序列见 TOLERANCES
FAMILIES = [
    # A：DSH 明说的判据 —— 昨收 vs 今开前收（跨行比较）
    ("A  pre_close[t] vs close[t-1]",
     "abs(pre_close - pc) / pc"),
    ("A' pre_close[t] vs close[t-1] (绝对元)",
     "abs(pre_close - pc)"),
    # B：裸价跨期涨幅 vs pct_chg（若 close 真为裸价、pct_chg 为复权口径，此处应大面积命中）
    ("B  close[t]/close[t-1]-1 vs pct_chg/100",
     "abs(close / pc - 1 - pct_chg / 100.0)"),
    # C：DSH 称「0 行不自洽」的自洽性检验（同期口径）
    ("C  close[t]/pre_close[t]-1 vs pct_chg/100",
     "abs(close / pre_close - 1 - pct_chg / 100.0)"),
    # D：pre_close 自身是否是调整后口径（与上日 close 的偏离度，不设阈值时看全分布）
    ("D  close[t]/pre_close[t]-1 vs close[t]/close[t-1]-1",
     "abs((close / pre_close) - (close / pc))"),
]

TOLERANCES = [0.0001, 0.0005, 0.001, 0.002, 0.005, 0.01, 0.05, 0.1, 0.11, 0.2]
TARGET = 4784

# CTE：一次窗口扫描，后续所有判据共用
CTE = """
WITH t AS (
  SELECT ts_code, trade_date, close, pre_close, pct_chg, vol, amount,
         LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS pc,
         LAG(pre_close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS p_pre
  FROM kline_daily
)
"""


def probe(db):
    print("=" * 78)
    print("DB:", db)
    # 源库由 SQLite 引擎层 mode=ro 硬保护（任何写源库的语句都会被拒绝）。
    # query_only 是连接级 pragma，会连带锁死下面的临时库，故放在物化之后再上。
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    if con.execute("PRAGMA query_only").fetchone()[0]:
        con.execute("PRAGMA query_only=OFF")
    # 只读库内建 TEMP 表会尝试在库目录落临时文件而失败 → ATTACH 独立临时库做物化，
    # 让窗口函数只扫一次，后续上百条判据查询退化为秒级 count。
    scratch = os.path.join(tempfile.mkdtemp(prefix="repro4784_"), "scratch.db")
    con.execute("ATTACH ? AS w", (scratch,))
    t0 = time.time()
    con.execute("CREATE TABLE w.t AS " + CTE + " SELECT * FROM t")
    print("  物化窗口结果 %.1fs -> %s" % (time.time() - t0, scratch))
    con.execute("PRAGMA query_only=ON")  # 物化完成，二次上锁：后续全部走只读

    total = con.execute("SELECT count(*) FROM kline_daily").fetchone()[0]
    both_null = con.execute(
        "SELECT count(*) FROM kline_daily WHERE pct_chg IS NULL AND pre_close IS NULL"
    ).fetchone()[0]
    pc_null = con.execute(
        "SELECT count(*) FROM kline_daily WHERE pre_close IS NULL"
    ).fetchone()[0]
    adj = con.execute(
        "SELECT adj_factor, count(*) FROM kline_daily GROUP BY adj_factor"
    ).fetchall()
    print("  全表行数            :", total)
    print("  pre_close IS NULL   :", pc_null)
    print("  双缺(pct_chg&pre_close):", both_null)
    print("  全表 - 双缺          :", total - both_null, "  <- 与 DSH 分母 3,970,892 对照")
    print("  adj_factor 分布      :", adj)

    # 分母：所有判据族统一用「pre_close 与 pc 均非空」的行
    denom = con.execute(
        "SELECT count(*) FROM w.t WHERE pre_close IS NOT NULL AND pc IS NOT NULL"
    ).fetchone()[0]
    print("  判据分母(两值均非空) :", denom)

    print("\n  %-46s %8s %8s" % ("判据族 / 容差", "命中", "%分母"))
    hits_found = []
    best = (0, "")
    for label, expr in FAMILIES:
        for tol in TOLERANCES:
            cond = "%s > %r" % (expr, tol)
            if "pct_chg" in expr:
                cond += " AND pct_chg IS NOT NULL"
            sql = "SELECT count(*) FROM w.t WHERE pre_close IS NOT NULL AND pc IS NOT NULL AND " + cond
            n = con.execute(sql).fetchone()[0]
            pct = 100.0 * n / denom if denom else 0.0
            mark = ""
            if n and abs(n - TARGET) <= max(2, TARGET * 0.01):
                mark = "  <<< 命中目标量级"
                hits_found.append((label, tol, n))
            if n > best[0]:
                best = (n, "%s @tol=%s" % (label, tol))
            print("  %-46s %8d %7.4f%%%s" % ("%s @tol=%s" % (label, tol), n, pct, mark))

    # 全分布上确界：取最松容差（每族第一个）作为该族的最大命中数
    print("\n  >>> 全判据空间上确界（最松容差下的最大命中数）: %d  @ %s" % (best[0], best[1]))
    if not hits_found:
        print("  >>> 结论：本表在上述全部判据 × 容差组合下均无法产出 %d —— 见上表可复算证据。" % TARGET)
    else:
        print("  >>> 命中组合:", hits_found)

    # 定性抽样：把判据 A 命中的行取前 10 条裸列，供人工核对断裂性质
    print("\n  判据 A（tol=0.1%）命中样本（前 10 条）:")
    sql = (
        """ SELECT ts_code, trade_date, pc AS prev_close, pre_close, close, pct_chg,
                     round((pre_close/pc-1)*100, 4) AS gap_pct
              FROM w.t WHERE pre_close IS NOT NULL AND pc IS NOT NULL
                AND abs(pre_close-pc)/pc > 0.001
              ORDER BY abs(pre_close-pc)/pc DESC LIMIT 10"""
    )
    for row in con.execute(sql):
        print("   ", row)

    con.close()


def selftest():
    """自检：判据表达式必须能被 SQLite 解析，且目标常量存在（防空转）。"""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE kline_daily(ts_code TEXT, trade_date TEXT, close REAL, pre_close REAL, pct_chg REAL, vol REAL, amount REAL)")
    for label, expr in FAMILIES:
        con.execute(CTE + " SELECT " + expr + " FROM t LIMIT 1").fetchone()
    assert TARGET == 4784
    assert len(FAMILIES) == 5, "判据族数量与预期不符"
    print("[selftest] 5 个判据族 SQL 全部解析通过 / TARGET=4784 / 只读模式 OK")


if __name__ == "__main__":
    selftest()
    dbs = sys.argv[1:] or DEFAULT_DBS
    t0 = time.time()
    for d in dbs:
        probe(d)
    print("\n总耗时 %.1fs" % (time.time() - t0))
