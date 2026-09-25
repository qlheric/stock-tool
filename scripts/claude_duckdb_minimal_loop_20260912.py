# -*- coding: utf-8 -*-
"""DuckDB 分析旁路最小闭环：SQLite 只读 → Parquet 导出 → DuckDB 扫描。

DSH 派单 20260912-0845-claude-duckdb-minimal-loop（P2）。

== 纪律（写死，防走偏）==
- 生产库**只读**（sqlite URI `mode=ro`），不写生产库、不改 schema、不引入生产写入路径。
- 只做**一条链**：全A 横截面 / 因子工厂口径 → 导出 Parquet → DuckDB read_parquet 扫描。
- **数值一致性先跑**：两侧不一致即打印差异并以退出码 2 结束，不带着差异往下走。

== 口径（沿用生产现口径，不新造）==
股票池 = `financial_factor_service._sample_pool(limit=None)`：
    stock_basic.is_active = 1 且 name 不含 'ST' 且 ts_code 不以 '.BJ' 结尾
因子 = `volume_price_factor.amplitude`：amplitude = (high - low) / pre_close
    （`knowledge/decisions/2026-09-11-price-caliber-adjustment.md`：绝对价格只作比值，
      pre_close 缺失/为 0 时该股当日不入因子）

== 一致性的硬保证 ==
两侧跑的是**同一段 SQL 文本**，DuckDB 侧仅把表名替换成 `read_parquet('<路径>')`。
故本对照验证的是「导出链路零损失 + 两个 SQL 引擎数值一致」，而非因子公式本身的正确性
（公式两侧共用同一段 SQL，天然同一口径）。

== 用法 ==
    backend\\.venv\\Scripts\\python.exe scripts\\claude_duckdb_minimal_loop_20260912.py
"""
from __future__ import annotations

import math
import os
import sqlite3
import struct
import sys
import time
from statistics import median

sys.stdout.reconfigure(encoding="utf-8")

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

DB_RO = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
OUT_DIR = r"G:\workagent1\stock-tool\data\cache\duckdb_loop"
REPEAT = 3  # 每个查询重复次数，报「首次（冷）」+「重复中位数（热）」

# ---------------------------------------------------------------- 同一段 SQL
# 两侧共用；WHERE 用 `>=` 一种形式，单日档传该日、多日档传窗口首日 → SQL 文本完全相同。
SQL_DETAIL = """
SELECT k.ts_code, (k.high - k.low) / k.pre_close AS amplitude
FROM kline_daily k
JOIN stock_basic b ON b.ts_code = k.ts_code
WHERE k.trade_date >= ?
  AND b.is_active = 1
  AND b.name NOT LIKE '%ST%'
  AND k.ts_code NOT LIKE '%.BJ'
  AND k.pre_close IS NOT NULL
  AND k.pre_close <> 0
ORDER BY k.ts_code, k.trade_date
"""

SQL_AGG = """
WITH x AS (
  SELECT k.ts_code, k.trade_date, (k.high - k.low) / k.pre_close AS amplitude
  FROM kline_daily k
  JOIN stock_basic b ON b.ts_code = k.ts_code
  WHERE k.trade_date >= ?
    AND b.is_active = 1
    AND b.name NOT LIKE '%ST%'
    AND k.ts_code NOT LIKE '%.BJ'
    AND k.pre_close IS NOT NULL
    AND k.pre_close <> 0
)
SELECT x.trade_date, count(*) AS n, min(amplitude) AS mn, max(amplitude) AS mx,
       sum(amplitude) AS s, avg(amplitude) AS av
FROM x
GROUP BY x.trade_date
ORDER BY x.trade_date
"""


# ---------------------------------------------------------------- 工具
def bit_same(a, b) -> bool:
    """IEEE754 逐位比较（含符号零/NaN 位型）。非浮点退化为 ==。"""
    if isinstance(a, float) and isinstance(b, float):
        return struct.pack("<d", a) == struct.pack("<d", b)
    return a == b


def fetch_all(conn, sql, params):
    """统一取数接口：sqlite3.Connection.execute 返回 Cursor，duckdb 返回连接自身，两者皆有
    `.description` / `.fetchall()`。"""
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


def timed(fn, repeat: int = REPEAT):
    """执行 fn 若干次，返回 (结果, 首次秒, 中位秒)。"""
    t0 = time.perf_counter()
    out = fn()
    first = time.perf_counter() - t0
    ts = []
    for _ in range(repeat - 1):
        t0 = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t0)
    return out, first, (median(ts) if ts else first)


_PA_TYPE = {"INTEGER": pa.int64(), "VARCHAR": pa.string(), "TEXT": pa.string(),
            "FLOAT": pa.float64(), "REAL": pa.float64()}


def _schema_of(con, tbl: str) -> pa.Schema:
    """按 SQLite 声明类型显式建 Arrow schema —— 分批写 Parquet 时避免「某批全 NULL 被推成
    null type」导致各批 schema 不一致（ParquetWriter 会直接报错）。"""
    return pa.schema([(r[1], _PA_TYPE.get(r[2].split("(")[0].upper(), pa.string()))
                      for r in con.execute(f"PRAGMA table_info({tbl})")])


def export_parquet(con, d0: str, tag: str, chunk: int = 200_000):
    """从只读 SQLite 导出原始行到 Parquet，返回 (kline 路径, basic 路径, 秒, 统计)。

    导出**原始行不做池过滤** —— 池过滤留在查询侧，保证两侧口径是同一段 SQL。
    分批流式写，全表档（400 万行）不会一次性进内存。
    """
    os.makedirs(OUT_DIR, exist_ok=True)
    stats, t0 = {}, time.perf_counter()
    paths = []
    for tbl, where in (("kline_daily", "WHERE trade_date >= ?"), ("stock_basic", "")):
        cur = con.execute(f"SELECT * FROM {tbl} {where}", (d0,) if where else ())
        schema = _schema_of(con, tbl)
        path = os.path.join(OUT_DIR, f"{tbl}_{tag}.parquet")
        writer, n = pq.ParquetWriter(path, schema, compression="zstd"), 0
        while True:
            rows = cur.fetchmany(chunk)
            if not rows:
                break
            writer.write_table(pa.Table.from_pylist(
                [dict(zip(schema.names, r)) for r in rows], schema=schema))
            n += len(rows)
        writer.close()
        stats[tbl] = {"rows": n, "cols": len(schema.names),
                      "mb": round(os.path.getsize(path) / 1024 / 1024, 2)}
        paths.append(path)
    return paths[0], paths[1], time.perf_counter() - t0, stats


def duck_sql(sql: str, kp: str, bp: str) -> str:
    """把同一段 SQL 的表名换成 Parquet 扫描，其余一字不动。"""
    return sql.replace("FROM kline_daily k", f"FROM read_parquet('{kp}') k") \
              .replace("JOIN stock_basic b", f"JOIN read_parquet('{bp}') b")


def diff_rows(sqlite_rows, duck_rows, float_cols: set[int], head: int = 5):
    """逐行逐列比对。返回 (是否完全逐位一致, 差异明细行)。"""
    if len(sqlite_rows) != len(duck_rows):
        return False, [f"行数不等：SQLite={len(sqlite_rows)} DuckDB={len(duck_rows)}"]
    n_bit, n_val, max_abs, samples = 0, 0, 0.0, []
    for a, b in zip(sqlite_rows, duck_rows):
        for i, (x, y) in enumerate(zip(a, b)):
            if bit_same(x, y):
                continue
            n_bit += 1
            if i in float_cols and isinstance(x, float) and isinstance(y, float):
                d = abs(x - y)
                if d > 0:
                    n_val += 1
                    max_abs = max(max_abs, d)
            if len(samples) < head:
                samples.append(f"    行{a[0]} 列{i}: sqlite={x!r} duckdb={y!r}")
    detail = [f"逐位不一致单元格 {n_bit} 个（其中真实数值差 {n_val} 个，最大绝对差 {max_abs:g}）"]
    detail += samples
    return n_bit == 0, detail


SQL_SUM_PLAIN = """
SELECT sum(amplitude) FROM (
  SELECT (k.high - k.low) / k.pre_close AS amplitude
  FROM kline_daily k
  JOIN stock_basic b ON b.ts_code = k.ts_code
  WHERE k.trade_date >= ? AND b.is_active = 1 AND b.name NOT LIKE '%ST%'
    AND k.ts_code NOT LIKE '%.BJ' AND k.pre_close IS NOT NULL AND k.pre_close <> 0
)
"""

SQL_SUM_DUCK = """
SELECT sum(amplitude) AS s4,
       sum(amplitude::DECIMAL(38,20)) AS s_dec
FROM (
  SELECT (k.high - k.low) / k.pre_close AS amplitude
  FROM read_parquet('{kp}') k
  JOIN read_parquet('{bp}') b ON b.ts_code = k.ts_code
  WHERE k.trade_date >= ? AND b.is_active = 1 AND b.name NOT LIKE '%ST%'
    AND k.ts_code NOT LIKE '%.BJ' AND k.pre_close IS NOT NULL AND k.pre_close <> 0
)
"""


def locate_sum_diff(con_sql, kp, bp, d0) -> list[str]:
    """差异定位：判定聚合 sum/avg 的末位差是「浮点累加顺序」还是「数据/口径差异」。

    做法（输入一律是已逐位一致的明细值，排除「数据差异」这个解释）：
      1. Python 换 3 种累加顺序 + math.fsum 精确求和 → 直接检验顺序敏感性
      2. DuckDB threads=4 / threads=1 重算 → 检验是否并行分块导致
      3. DuckDB DECIMAL(38,20) 精确十进制求和 → 给出真值参照（换算法而非换顺序）
    若各值只在末位（~2ulp）内浮动、精确值落在其中 → 归因「累加顺序/算法」，非口径或数据差异。
    """
    out = [f"\n--- 差异定位（档 {d0}）---"]
    _, rows = fetch_all(con_sql, SQL_DETAIL, (d0,))
    vals = [r[1] for r in rows]
    exact = math.fsum(vals)                       # 精确求和 = 真值参照
    seq, rev, srt = 0.0, 0.0, 0.0
    for v in vals:
        seq += v                                   # 原序（ts_code, trade_date 升序）
    for v in reversed(vals):
        rev += v                                   # 逆序
    for v in sorted(vals):
        srt += v                                   # 按值升序
    sqlite_sum = fetch_all(con_sql, SQL_SUM_PLAIN, (d0,))[1][0][0]

    d1 = duckdb.connect()
    d1.execute("SET threads=1")
    s1 = d1.execute(SQL_SUM_DUCK.format(kp=kp, bp=bp), (d0,)).fetchone()[0]
    d1.close()
    d4 = duckdb.connect()
    d4.execute("SET threads=4")
    s4, s_dec = d4.execute(SQL_SUM_DUCK.format(kp=kp, bp=bp), (d0,)).fetchone()
    d4.close()

    def rel(x):
        return f"{(x - exact) / exact:+.3e}" if exact else "n/a"

    out.append(f"  n = {len(vals)} 行明细（该明细两侧已逐位一致）")
    out.append(f"  [顺序敏感性] Python 同一批数换顺序累加：")
    out.append(f"    原序(ts_code 升序) = {seq!r}   相对 fsum {rel(seq)}")
    out.append(f"    逆序              = {rev!r}   相对 fsum {rel(rev)}")
    out.append(f"    按值升序          = {srt!r}   相对 fsum {rel(srt)}")
    out.append(f"    三者是否逐位相同: {'是' if bit_same(seq, rev) and bit_same(seq, srt) else '否 ← 求和顺序敏感（铁证）'}")
    out.append(f"  [真值] Python math.fsum = {exact!r}")
    out.append(f"  [SQLite] sum() = {sqlite_sum!r}   相对 fsum {rel(sqlite_sum)}")
    out.append(f"  [DuckDB] sum() threads=4 = {s4!r}   相对 fsum {rel(s4)}")
    out.append(f"  [DuckDB] sum() threads=1 = {s1!r}   相对 fsum {rel(s1)}")
    out.append(f"  [DuckDB] sum() DECIMAL(38,20) 精确 = {s_dec!r}   相对 fsum {rel(float(s_dec))}")
    out.append(f"  threads=4 vs threads=1 是否逐位相同: "
               f"{'是（与并行度无关）' if bit_same(s4, s1) else '否（并行分块影响累加）'}")
    out.append(f"  DECIMAL 精确值 float 化 vs fsum 是否逐位相同: "
               f"{'是 ← fsum 即真值' if float(s_dec) == exact else '否'}")
    return out


def compare_case(name: str, con_sql, con_duck, kp: str, bp: str, d0: str,
                 enable_locate: bool = True):
    """跑一档对照：明细逐位 + 聚合逐位 + 耗时。返回 (是否通过, 证据行列表)。"""
    out = [f"\n{'=' * 78}\n[{name}] 窗口起点 = {d0}\n{'=' * 78}"]
    ok = True

    # --- 明细逐位 ---
    (_, s_rows), s_first, s_med = timed(lambda: fetch_all(con_sql, SQL_DETAIL, (d0,)))
    (_, d_rows), d_first, d_med = timed(
        lambda: fetch_all(con_duck, duck_sql(SQL_DETAIL, kp, bp), (d0,)))
    same, detail = diff_rows(s_rows, d_rows, float_cols={1})
    ok &= same
    out.append(f"[明细] amplitude 逐股逐位  行数 SQLite={len(s_rows)} DuckDB={len(d_rows)}")
    out.append(f"  一致性: {'✅ 完全逐位一致' if same else '❌ 不一致'}")
    out += [f"  {l}" for l in detail]
    out.append(f"  耗时: SQLite 首次 {s_first * 1000:.2f}ms / 热中位 {s_med * 1000:.2f}ms"
               f"  |  DuckDB 首次 {d_first * 1000:.2f}ms / 热中位 {d_med * 1000:.2f}ms"
               f"  |  热倍率 SQLite/DuckDB = {s_med / d_med:.2f}x")

    # --- 横截面聚合逐位 ---
    (_, s_agg), sa_first, sa_med = timed(lambda: fetch_all(con_sql, SQL_AGG, (d0,)))
    (_, d_agg), da_first, da_med = timed(
        lambda: fetch_all(con_duck, duck_sql(SQL_AGG, kp, bp), (d0,)))
    same_a, detail_a = diff_rows(s_agg, d_agg, float_cols={2, 3, 4, 5})
    ok &= same_a
    out.append(f"[聚合] 按日横截面 n/min/max/sum/avg  分组数 SQLite={len(s_agg)} DuckDB={len(d_agg)}")
    out.append(f"  一致性: {'✅ 完全逐位一致' if same_a else '❌ 不一致'}")
    out += [f"  {l}" for l in detail_a]
    if not same_a and enable_locate:
        out += locate_sum_diff(con_sql, kp, bp, d0)
    if s_agg:
        out.append(f"  样本(首日): n={s_agg[0][1]} mn={s_agg[0][2]!r} mx={s_agg[0][3]!r}")
        out.append(f"              sum={s_agg[0][4]!r}")
        out.append(f"              avg={s_agg[0][5]!r}")
    out.append(f"  耗时: SQLite 首次 {sa_first * 1000:.2f}ms / 热中位 {sa_med * 1000:.2f}ms"
               f"  |  DuckDB 首次 {da_first * 1000:.2f}ms / 热中位 {da_med * 1000:.2f}ms"
               f"  |  热倍率 SQLite/DuckDB = {sa_med / da_med:.2f}x")
    return ok, out


def main() -> int:
    con_sql = sqlite3.connect(DB_RO, uri=True)
    con_duck = duckdb.connect()
    con_duck.execute("SET memory_limit='2GB'")
    con_duck.execute("SET threads=4")

    print(f"[环境] duckdb={duckdb.__version__} pyarrow={pa.__version__} python={sys.version.split()[0]}")

    # 取最近交易日序列（只读）
    dates = [r[0] for r in con_sql.execute(
        "SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date DESC LIMIT 20")]
    latest = dates[0]
    print(f"[数据] 最近交易日 {latest}；取最近 {len(dates)} 日做窗口（{dates[-1]} ~ {latest}）")

    # 三档：单日全A / 20 日 / 全表（全表档用于给「是否推广」提供规模证据）
    cases = [
        ("A 单日全A", latest, "d1"),
        (f"B 最近{len(dates)}日", dates[-1], "d20"),
        ("C 全表（参考档，非派单最低要求）", "0000-00-00", "all"),
    ]
    if os.environ.get("DUCKDB_LOOP_SKIP_ALL"):   # 迭代调试用：跳过 90s 的全表导出档
        cases = cases[:2]

    all_ok, report = True, []
    for name, d0, tag in cases:
        t0 = time.perf_counter()
        kp, bp, exp_s, stats = export_parquet(con_sql, d0, tag)
        total_s = time.perf_counter() - t0
        print(f"\n[导出·{tag}] {exp_s:.2f}s（含写盘 {total_s:.2f}s）"
              f"  kline_daily={stats['kline_daily']['rows']} 行 "
              f"{stats['kline_daily']['mb']}MB | stock_basic={stats['stock_basic']['rows']} 行 "
              f"{stats['stock_basic']['mb']}MB")
        ok, lines = compare_case(name, con_sql, con_duck, kp, bp, d0,
                                 enable_locate=(tag != "all"))
        export_line = (f"[导出] 档{tag}: {stats['kline_daily']['rows']} 行 → "
                       f"{stats['kline_daily']['mb']}MB zstd，SQLite→Parquet 耗时 {exp_s:.2f}s")
        report.append(f"\n{'#' * 78}\n{name}   导出档={tag}\n{'#' * 78}")
        report.append(export_line)
        report += lines
        print("\n".join(lines))
        print(f"[{name}] {'PASS' if ok else 'FAIL'}")
        all_ok &= ok

    con_sql.close()
    con_duck.close()

    print("\n" + "=" * 78)
    print(f"总结论: {'✅ 全部档位逐位一致，可继续评估推广' if all_ok else '❌ 存在不一致，停止，不推广'}")
    print("=" * 78)
    with open(os.path.join(OUT_DIR, "_evidence.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(report))
    return 0 if all_ok else 2


if __name__ == "__main__":
    sys.exit(main())
