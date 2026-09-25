# -*- coding: utf-8 -*-
"""0032（涨跌停边界取证）子代理关键断言 · **独立抽验**（只读）

背景：子代理报告 `00-Inbox/Drafts/2026-09-24-r412-涨跌停边界四项取证复核-claude.md`
**反驳了 DSH 的 ⒜ 读数**（DSH 分母 22,271 / 越档 72 / 命中率 0.32% / 问题股 54；
子代理称实际 1,669 / 137 / 8.21% / 98）。其归因为：

  · `kline_daily` 从 **2023-08-15** 才开始 ⇒ DSH 的窗口分母算错；
  · `WHERE pre_close IS NOT NULL` 把**新股首日**整行滤掉（新股首日 pre_close 为 NULL）
    ⇒ `seq[:5]` 实际取到第 2–6 天，第 2 天被整段跳过；
  · `kline_minute.freq` **恒为 `'5'`**（5 分钟线而非 1 分钟），且 OHLC 列大面积为 NULL。

**我只抽验可机械复算的三条**（第 1、2、3 条），越档 137 那一项需要复刻其算法，暂不复算。

只读：DB 以 `mode=ro` 打开。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\claude_r412_spotcheck.py
"""
import os
import sqlite3
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
TOL = 0.005  # 越档容差（子代理口径：|Δ| 超涨跌停幅 + 0.5% 视为越档；此处仅用于展示）


def q(con, sql, *a):
    return con.execute(sql, a).fetchall()


def main() -> int:
    con = sqlite3.connect(DB, uri=True)
    print("== 抽验① `kline_daily` 窗口起点（子代理断言：2023-08-15）==")
    lo, hi, n = q(con, "SELECT MIN(trade_date), MAX(trade_date), COUNT(*) FROM kline_daily")[0]
    print("   MIN={}  MAX={}  总行数={:,}".format(lo, hi, n))
    # 注：`MIN(trade_date)` 返回带连字符的 '2023-08-15'，比较前先归一化
    # （首版漏了这一步 ⇒ 明明成立却被判「不成立」，量具自身的假红）
    print("   ⇒ 断言 {}".format(
        "成立" if str(lo).replace("-", "") == "20230815" else "**不成立**（实测 %s）" % lo))

    print()
    print("== 抽验② 新股首日 `pre_close IS NULL`（子代理断言：418/418 全为 NULL）==")
    tot_null = q(con, "SELECT COUNT(*) FROM kline_daily WHERE pre_close IS NULL")[0][0]
    print("   pre_close 为 NULL 的总行数 = {:,} / {:,} ({:.2%})".format(tot_null, n, tot_null / n if n else 0))
    # 每只票的**首日** pre_close 是否 NULL（一条 SQL 取首日，避免逐票 N 次查询）
    first_rows = q(con, """
        SELECT d.ts_code, d.pre_close
        FROM kline_daily d
        JOIN (SELECT ts_code, MIN(trade_date) AS md FROM kline_daily GROUP BY ts_code) f
          ON d.ts_code = f.ts_code AND d.trade_date = f.md
    """)
    n_first = len(first_rows)
    first_null = sum(1 for _, pc in first_rows if pc is None)
    print("   每票首日 pre_close 为 NULL 的只数 = {} / {} ({:.2%})".format(
        first_null, n_first, first_null / n_first if n_first else 0))
    print("   ⇒ 「首日 pre_close 普遍为 NULL」{}".format(
        "成立" if n_first and first_null / n_first > 0.95 else "**存疑**"))

    print()
    print("== 抽验③ `kline_minute.freq` 取值（子代理断言：恒为 '5'）==")
    rows = q(con, "SELECT freq, COUNT(*) FROM kline_minute GROUP BY freq ORDER BY 2 DESC")
    for f, c in rows:
        print("   freq={!r:<8} 行数={:,}".format(f, c))
    print("   ⇒ {}".format("恒为 '5'（无 1 分钟线）" if len(rows) == 1 and str(rows[0][0]) == "5"
                           else "**有多种 freq**，断言需修正"))

    print()
    print("== 抽验④ `kline_minute` OHLC 列空值率（子代理断言：约 86.7% NULL）==")
    ncm = q(con, "SELECT COUNT(*) FROM kline_minute")[0][0]
    cnt = Counter()
    for col in ("open", "high", "low", "close"):
        try:
            c = q(con, "SELECT COUNT(*) FROM kline_minute WHERE {} IS NULL".format(col))[0][0]
        except sqlite3.OperationalError as e:
            print("   列 {} 不存在：{}".format(col, e))
            continue
        cnt[col] = c
        print("   {:<6} NULL = {:,} / {:,} ({:.2%})".format(col, c, ncm, c / ncm if ncm else 0))
    if cnt:
        avg = sum(cnt.values()) / (len(cnt) * ncm) if ncm else 0
        print("   四列平均空值率 = {:.2%}".format(avg))
        print("   ⇒ 断言 86.7% {}".format("接近" if abs(avg - 0.867) < 0.05 else "**偏离较大**"))

    con.close()
    print()
    print("== 小结 ==")
    print("   本脚本只复算了可机械核对的三条；**越档 137 / 命中率 8.21% 未复算**（需复刻算法）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
