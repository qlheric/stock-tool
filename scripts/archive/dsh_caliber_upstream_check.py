# -*- coding: utf-8 -*-
"""裁 §四.2 前必做的前置：`klines.close` 到底是原始价还是复权价。

代验通道指出：screener_service:489/496/507 是否真错，**取决于上游 `close` 是否已复权**。
本脚本只回答这一件事，不下别的结论。
"""
import sqlite3
from urllib.parse import quote

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:" + quote(DB) + "?mode=ro", uri=True)
log = lambda m: print(m, flush=True)  # noqa: E731

log("=" * 74)
log("① 300803.SZ 除权日前后：close / pre_close / pct_chg / adj_factor 四列并列")
log("=" * 74)
rows = con.execute(
    "SELECT trade_date, close, pre_close, pct_chg, adj_factor FROM kline_daily "
    "WHERE ts_code='300803.SZ' AND trade_date BETWEEN '2026-09-17' AND '2026-09-23' "
    "ORDER BY trade_date"
).fetchall()
for d, c, p, pc, af in rows:
    log(f"   {d}  close={c:>8}  pre_close={p:>8}  pct_chg={pc:>8}  adj_factor={af}")

log("")
log("   判据：`close` 若为**复权价**，则除权日**不应跳空**（应连续）。")
if len(rows) >= 2:
    prev_c = rows[-2][1]
    cur_c = rows[-1][1]
    cur_p = rows[-1][2]
    log(f"   实测：前一日 close={prev_c} → 除权日 close={cur_c}"
        f"（{'跳空 -' + format(prev_c - cur_c, '.2f') if prev_c and cur_c and prev_c > cur_c else '未跳空'}）")
    log(f"         而除权日 pre_close={cur_p}（= 除权参考价）与 prev close={prev_c} 不等 ⇒ "
        f"{'★ close 是**原始价**（未复权）' if prev_c != cur_p else 'close 可能已复权'}")

log("")
log("=" * 74)
log("② adj_factor 是否随除权变化（若变化 ⇒ 复权信息在该列，未并入 close）")
log("=" * 74)
afs = [(d, af) for d, _, _, _, af in rows]
log(f"   adj_factor 序列 = {afs}")
uniq = {af for _, af in afs}
log(f"   取值集合 = {uniq} ⇒ {'★ 除权日前后 adj_factor 发生变化' if len(uniq) > 1 else '（窗口内未变）'}")

log("")
log("=" * 74)
log("③ 全表：close 是否已复权（用「同票相邻日 close 跳空但 pct_chg 平稳」的比例自证）")
log("=" * 74)
q = """
WITH x AS (
  SELECT ts_code, trade_date, close, pre_close, pct_chg,
         LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
  FROM kline_daily WHERE trade_date >= '2026-08-01'
)
SELECT COUNT(*) AS n,
       SUM(CASE WHEN prev_close IS NOT NULL AND ABS(close/prev_close - 1) > 0.11 THEN 1 ELSE 0 END) AS gap
FROM x
"""
n, gap = con.execute(q).fetchone()
log(f"   2026-08-01 起相邻日样本 = {n}，其中 |close/prev_close-1| > 11% 的 = {gap}（{gap/n*100:.4f}%）")
log("   （A 股单日涨跌幅上限 10%（ST 5%/科创创业 20%）；科创创业 20% 不算跳空，故取 11% 只为看量级）")
log(f"   ⇒ 若 close 已复权，该比例应≈0；实测 {gap} 条 ⇒ 多为正常 20% 板波动，须逐条看")
gaprows = con.execute(q.replace("SELECT COUNT(*) AS n,\n       SUM", "SELECT 1 AS n,\n       SUM")).fetchall()
sample = con.execute(
    """
    WITH x AS (
      SELECT ts_code, trade_date, close, pre_close, pct_chg,
             LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
      FROM kline_daily WHERE trade_date >= '2026-08-01'
    )
    SELECT ts_code, trade_date, prev_close, close, pre_close, pct_chg
    FROM x WHERE prev_close IS NOT NULL AND ABS(close/prev_close-1) > 0.11
    ORDER BY ABS(close/prev_close-1) DESC LIMIT 8
    """
).fetchall()
log("   最大 8 条（看 pre_close 是否 ≠ prev_close，判除权）：")
for ts, d, pc, c, p, pct in sample:
    flag = "★ 除权（pre_close≠前收）" if p and pc and abs(p - pc) > 0.01 else "普通波动"
    log(f"     {ts} {d} 前收={pc} 收={c} pre_close={p} pct={pct}  {flag}")

con.close()
