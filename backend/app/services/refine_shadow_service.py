# -*- coding: utf-8 -*-
"""影子实验服务（2026-09-19 DSH · 件⑲ 待拍项已获老大「可以」）—— **只记录，绝不改生产输出**

设计件：`AI-Suggestions/2026-09-19-精选层影子实验设计-dsh.md`（判据事前写死）。
本模块职责：在 `refine_service.refine_stocks()` 算出**真实 Top-N** 之后，**另行按反向分**排一遍候选池，
把「真实榜 / 影子榜 / 重合数」追加到台账 CSV。

**硬边界**：
  * **不改** `refine_stocks` 的返回（调用方拿到的列表一字不动）；
  * **任何异常一律吞掉**（影子坏掉绝不影响选股）——由调用方 try/except + 本模块内部再兜一层；
  * 落盘**只**在 `G:\\Obsidian\\AI_Project_Memory\\00-Inbox\\Drafts\\refine_shadow\\`
    （**禁写 `stock-tool\\data\\`**：会触发 E2E 隔离栈「生产 data/ 零新件」断言）；
  * 反向分**事前定死**（设计件 §二）：`shadow_score = −rank_pct(ret_60) − rank_pct(ret_20) + rank_pct(amount_20)`
    三项均为**当日全市场截面秩**；**影子期内不许改规则**（改 = 作废本轮）。
  * 全市场秩**按日记忆化**（8 个 screener + morning + tail 同日只算一次）。

**⑪ 候选池埋点（2026-09-20 DSH 决策件 `2026-09-20-shadow-candidate-pool-instrumentation.md` · 老大拍板「丙」）**：
  * 根因：台账只落两侧 top10 的代码，**候选池一个字段没存** ⇒ 池来自 live screener（依赖当时的信号分与库状态），
    **事后无法由 kline 重建** ⇒ 影子榜不可历史回放。
  * 本埋点把**传入的完整候选池**逐行 upsert 进 `G:\\workagent1\\shadow_pool\\shadow_pool.db`（单文件 SQLite，append-only），
    含三个 **live 侧不可重建**的值（`signal_score` / `refine_score` / `trend_level`）+ 三因子原值 + 全市场秩。
  * **落点硬约束**：禁落 `stock-tool\\data\\`（E2E 隔离栈对生产 data/ 取快照比对，新增/修改/删除都拒）。
  * **行为一字不改**：影子榜口径（`shadow_score` 公式与**输入域**）**一字不动**；`refine_stocks` 返回对象不变。
  * **只从上线日起可回放**：既有台账历史行仍不可重建（池子当时没留）。
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import sqlite3

SHADOW_DIR = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts\refine_shadow"
LEDGER = os.path.join(SHADOW_DIR, "shadow_ledger.csv")
DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
LOOKBACK = 61          # 算 ret_60 需要的交易日数（收盘价序列）
AMT_WIN = 20           # 算 amount_20 的窗口

# —— ⑪ 候选池埋点落点（决策件 §二①：单文件 SQLite，**禁落 stock-tool\data\**）——
POOL_DIR = r"G:\workagent1\shadow_pool"
POOL_DB = os.path.join(POOL_DIR, "shadow_pool.db")
POOL_ARCHIVE_DIR = os.path.join(POOL_DIR, "archive")
POOL_MAX_BYTES = 300 * 1024 * 1024   # 体积滚动阈值（决策件 §二⑤）
POOL_MAX_MONTHS = 24                 # 年龄滚动阈值（月）

_POOL_DDL = """
CREATE TABLE IF NOT EXISTS pool (
    date        TEXT    NOT NULL,   -- 交易日 YYYY-MM-DD
    ts_code     TEXT    NOT NULL,   -- 代码
    source      TEXT    NOT NULL,   -- 调用入口（screener_<id> / industry_* / morning / unknown）
    name        TEXT,
    signal_score   REAL,            -- ↓ 三个 live 侧不可重建的值（本埋点核心价值）
    refine_score   REAL,
    trend_level    INTEGER,
    r60         REAL,               -- 三因子原值
    r20         REAL,
    amt20       REAL,
    r60_rank    REAL,               -- 当日全市场截面秩（0~1，与 _market_ranks 同口径）
    r20_rank    REAL,
    amt_rank    REAL,
    in_real_top INTEGER NOT NULL DEFAULT 0,   -- 是否进了真实榜（0/1）
    written_at  TEXT    NOT NULL,
    PRIMARY KEY (date, ts_code, source)       -- upsert 幂等键
)
"""

_POOL_UPSERT = """
INSERT INTO pool (date, ts_code, source, name, signal_score, refine_score, trend_level,
                  r60, r20, amt20, r60_rank, r20_rank, amt_rank, in_real_top, written_at)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(date, ts_code, source) DO UPDATE SET
    name=excluded.name, signal_score=excluded.signal_score, refine_score=excluded.refine_score,
    trend_level=excluded.trend_level, r60=excluded.r60, r20=excluded.r20, amt20=excluded.amt20,
    r60_rank=excluded.r60_rank, r20_rank=excluded.r20_rank, amt_rank=excluded.amt_rank,
    in_real_top=excluded.in_real_top, written_at=excluded.written_at
"""

_memo: dict = {}       # date -> {ts_code: (r60, r20, amt, r60_rank, r20_rank, amt_rank)}


def _log(msg: str) -> None:
    try:
        os.makedirs(SHADOW_DIR, exist_ok=True)
        with io.open(os.path.join(SHADOW_DIR, "_shadow.log"), "a", encoding="utf-8") as f:
            f.write("%s | %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def _market_ranks(date: str) -> dict:
    """当日**全市场**截面秩（ret_60 / ret_20 / amount_20）—— 按日记忆化。

    返回 `{code: (r60, r20, amt, r60_rank, r20_rank, amt_rank)}`：**前 3 为原值、后 3 为秩**。
    （⑪ 埋点需要原值入库；`shadow_pick` 只用后 3 位 ⇒ **影子榜口径逐位不变**。）
    """
    if date in _memo:
        return _memo[date]
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True, timeout=60)
    try:
        days = [r[0] for r in con.execute(
            "SELECT DISTINCT trade_date FROM kline_daily WHERE trade_date <= ? "
            "ORDER BY trade_date DESC LIMIT ?", (date, LOOKBACK))]
        if len(days) < 21:
            _memo[date] = {}
            return {}
        lo = days[-1]
        rows = con.execute(
            "SELECT ts_code, trade_date, close, amount FROM kline_daily "
            "WHERE trade_date >= ? AND trade_date <= ? AND ts_code NOT LIKE '%.BJ'",
            (lo, date)).fetchall()
    finally:
        con.close()

    px: dict = {}
    for code, d, close, amount in rows:
        px.setdefault(code, {})[d] = (close, amount)
    d0, d60, d20 = days[0], days[-1], days[-min(21, len(days))]
    vals = []
    for code, m in px.items():
        if d0 not in m or d60 not in m:
            continue
        c0, c60 = m[d0][0], m[d60][0]
        if not c0 or not c60 or c60 <= 0:
            continue
        r60 = c0 / c60 - 1.0
        r20 = None
        if d20 in m and m[d20][0]:
            r20 = c0 / m[d20][0] - 1.0
        amts = [m[d][1] for d in days[-AMT_WIN:] if d in m and m[d][1]]
        amt = sum(amts) / len(amts) if amts else None
        if r20 is None or amt is None:
            continue
        vals.append((code, r60, r20, amt))
    if not vals:
        _memo[date] = {}
        return {}

    def _rank(idx):
        s = sorted(range(len(vals)), key=lambda i: vals[i][idx])
        out = {}
        n = len(s)
        for pos, i in enumerate(s):
            out[vals[i][0]] = pos / max(n - 1, 1)
        return out

    r60r, r20r, amtr = _rank(1), _rank(2), _rank(3)
    _memo[date] = {c: (r60, r20, amt, r60r[c], r20r[c], amtr[c]) for c, r60, r20, amt in vals}
    return _memo[date]


def shadow_pick(refined: list, date: str | None = None, top_n: int = 10) -> list:
    """按**事前写死的反向分**从同一候选池里排一遍 Top-N（不触碰真实榜）。"""
    date = date or dt.date.today().isoformat()
    ranks = _market_ranks(date)
    scored = []
    for r in refined:
        code = r.get("ts_code") or ""
        if code not in ranks:
            continue
        # 只取秩（后 3 位）—— 公式与输入域**逐字不动**（影子期内不许改规则）
        _, _, _, r60r, r20r, amtr = ranks[code]
        scored.append((code, -r60r - r20r + amtr, r.get("name", "")))
    scored.sort(key=lambda x: -x[1])
    return [{"ts_code": c, "name": n, "shadow_score": round(s, 4)} for c, s, n in scored[:top_n]]


def _archive_if_needed() -> None:
    """池体积滚动：`> 300MB` 或最早日期满 24 个月 ⇒ 归档（**只移不删**，`v1.8.12②`）。"""
    if not os.path.exists(POOL_DB):
        return
    over = os.path.getsize(POOL_DB) > POOL_MAX_BYTES
    if not over:
        try:
            con = sqlite3.connect(POOL_DB, timeout=5)
            try:
                row = con.execute("SELECT MIN(date) FROM pool").fetchone()
            finally:
                con.close()
            if row and row[0]:
                d0 = dt.date.fromisoformat(str(row[0])[:10])
                over = d0 <= dt.date.today() - dt.timedelta(days=POOL_MAX_MONTHS * 31)
        except Exception:            # noqa: BLE001 —— 归档判断失败不阻断写入
            over = False
    if over:
        os.makedirs(POOL_ARCHIVE_DIR, exist_ok=True)
        dst = os.path.join(POOL_ARCHIVE_DIR,
                           "shadow_pool-%s.db" % dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.replace(POOL_DB, dst)     # 同卷原子移动；只移不删
        _log("池已归档（只移不删）-> %s" % dst)


def record_pool(pool: list, real_top: list, date: str, source: str) -> int:
    """⑪ 候选池埋点：把**完整候选池**逐行 upsert 进 `shadow_pool.db`。**绝不抛出**。

    * 主键 `(date, ts_code, source)` ⇒ **同日多入口 union、互不覆盖**（决策件 §二③）；
    * `in_real_top` 按**真实榜**（= 台账那一份 `real_top`）标记；
    * 池成员之外的行（秩表里没有）跳过 —— 秩是回放的必要字段。
    """
    try:
        if not pool:
            return 0
        ranks = _market_ranks(date)
        if not ranks:
            return 0
        os.makedirs(POOL_DIR, exist_ok=True)
        _archive_if_needed()
        real = {str(r.get("ts_code") or "") for r in (real_top or [])}
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        src = source or "unknown"
        rows = []
        for r in pool:
            code = str(r.get("ts_code") or "")
            if not code or code not in ranks:
                continue
            r60, r20, amt, r60r, r20r, amtr = ranks[code]
            rows.append((date, code, src, r.get("name", ""),
                         r.get("signal_score"), r.get("refine_score"), r.get("trend_level"),
                         r60, r20, amt, r60r, r20r, amtr,
                         1 if code in real else 0, now))
        if not rows:
            return 0
        con = sqlite3.connect(POOL_DB, timeout=30)
        try:
            con.execute(_POOL_DDL)
            con.executemany(_POOL_UPSERT, rows)
            con.commit()
        finally:
            con.close()
        return len(rows)
    except Exception as exc:            # noqa: BLE001 —— 埋点坏掉绝不影响选股
        _log("record_pool 失败（已吞）：%r" % (exc,))
        return 0


def record(refined_top: list, date: str | None = None, source: str = "",
           pool: list | None = None) -> None:
    """把「真实榜 vs 影子榜」追加到台账，并 upsert ⑪ 候选池埋点。

    `source` = 调用入口标识（`screener_<id>` / `industry_*` / `morning`）；
    `pool` = **完整候选池**（未截断），缺省退回 `refined_top`。
    **本函数绝不抛出**（由调用方再兜一层）。
    """
    try:
        date = date or dt.date.today().isoformat()
        os.makedirs(SHADOW_DIR, exist_ok=True)
        shadow = shadow_pick(refined_top, date)
        real = [{"ts_code": r.get("ts_code", ""), "name": r.get("name", ""),
                 "refine_score": r.get("refine_score"), "signal_score": r.get("signal_score"),
                 "trend_level": r.get("trend_level")} for r in refined_top]
        rs = {x["ts_code"] for x in real}
        overlap = len(rs & {x["ts_code"] for x in shadow})
        new = not os.path.exists(LEDGER)
        with io.open(LEDGER, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "n_real", "n_shadow", "overlap", "real_top10", "shadow_top10"])
            w.writerow([date, len(real), len(shadow), overlap,
                        ";".join(x["ts_code"] for x in real),
                        ";".join(x["ts_code"] for x in shadow)])
        # ⑪ 候选池埋点（台账写完后、同一 try 内；内部再兜一层）
        record_pool(pool if pool is not None else refined_top, real, date, source)
    except Exception as exc:            # noqa: BLE001 —— 影子坏掉绝不影响选股
        _log("record 失败（已吞）：%r" % (exc,))
