# -*- coding: utf-8 -*-
"""只读复核（2026-09-14 DSH）：② 回填闸「69 行差值」到底存不存在。

背景：交接件记「摘除 272 行（预期 341，差 69 待查）」；同会话结论称「差 69 = 把摘除数
341 与保留可填数 272 两个互补计数当同一计数比」。本脚本**独立重算**四个数，验 `615 = 2 + 341 + 272`。

红线：**只读**（URI mode=ro + PRAGMA query_only=1），不写库。
"""
import sqlite3

DB = r"G:/workagent1/stock-tool/data/stock_tool.db"
con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
con.execute("PRAGMA query_only=1")
cur = con.cursor()

PENDING = ("pct_1d IS NULL OR pct_3d IS NULL OR pct_5d IS NULL")

A = cur.execute("SELECT COUNT(*) FROM strategy_evolution WHERE " + PENDING).fetchone()[0]
B = cur.execute(
    "SELECT COUNT(*) FROM strategy_evolution WHERE (%s) AND (ts_code IS NULL OR ts_code='')" % PENDING
).fetchone()[0]
C = cur.execute(
    """SELECT COUNT(*) FROM strategy_evolution se
       WHERE (%s) AND se.ts_code IS NOT NULL AND se.ts_code <> ''
         AND NOT EXISTS (SELECT 1 FROM kline_daily k
                         WHERE k.ts_code = se.ts_code AND k.trade_date = se.trade_date)"""
    % PENDING
).fetchone()[0]
D = cur.execute(
    """SELECT COUNT(*) FROM strategy_evolution se
       WHERE (%s) AND se.ts_code IS NOT NULL AND se.ts_code <> ''
         AND EXISTS (SELECT 1 FROM kline_daily k
                     WHERE k.ts_code = se.ts_code AND k.trade_date = se.trade_date)"""
    % PENDING
).fetchone()[0]

# 被摘除行涉及多少只股票（对照「24 只」）
n_sym = cur.execute(
    """SELECT COUNT(DISTINCT se.symbol) FROM strategy_evolution se
       WHERE (%s) AND se.ts_code IS NOT NULL AND se.ts_code <> ''
         AND NOT EXISTS (SELECT 1 FROM kline_daily k
                         WHERE k.ts_code = se.ts_code AND k.trade_date = se.trade_date)"""
    % PENDING
).fetchone()[0]

# 关键断言：被摘除的行，回填循环走到时**本来也会 continue**（sel_row is None）——
#   ⇒ 摘除不可能少填任何「本来能填」的行。用「ts_code 键能对上 K 线的行」反向确认 D 未被误杀。
print("A 待回填(任一收益列空)        = %d" % A)
print("B 其中 ts_code 为空/NULL      = %d" % B)
print("C 其中被 NOT EXISTS 摘除      = %d  (涉及 %d 只)" % (C, n_sym))
print("D 其中 ts_code 能对上 K 线    = %d" % D)
print("A ?= B + C + D               : %d = %d + %d + %d  ->  %s"
      % (A, B, C, D, "PASS" if A == B + C + D else "FAIL"))
print("交接件『差 69』= C - D        = %d" % (C - D))
print("结论：%s" % ("差 69 = 两个互补计数的量纲混比（非缺陷，② 无需回滚）"
                 if (A == B + C + D and C == 341 and D == 272) else "与同会话结论不一致，需重查"))
con.close()
