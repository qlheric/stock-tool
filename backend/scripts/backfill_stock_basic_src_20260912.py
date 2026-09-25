# -*- coding: utf-8 -*-
"""stock_basic 源数据补全：`industry` / `market` / `list_date` / `total_share` / `float_share` 五列。

派单：Dispatch-Queue/20260911-2150-claude-source-backfill-industry-market-float.md
探查：Drafts/2026-09-11-source-backfill-recon-claude.md（只读实测，结论全部成立）

================================================================================
🔴 运行纪律（默认不写库）
================================================================================
    python -m scripts.backfill_stock_basic_src_20260912            # 默认 == --dry-run，只读
    python -m scripts.backfill_stock_basic_src_20260912 --apply    # 真写库（需 DSH/主会话批准）

  * 不给 `--apply` 时连接串强制 `mode=ro`（URI 只读），**物理上不可能写库**；
  * 不给 `--apply` 时**不会**执行 checkpoint / 备份 / UPDATE / COMMIT 任何写动作。

================================================================================
🛡 幂等
================================================================================
  * 唯一键 `ts_code`（`ix_stock_basic_ts_code` UNIQUE 索引），动作是**纯 UPDATE**；
  * 同一份源数据重复执行 → 第二次计划行数为 0（值全等，见 `--dry-run` 输出的「无变化」列）；
  * 只 UPDATE 有实际差异的行；失败/中断可原样重跑，不产生重复行、不产生新表。

================================================================================
💾 备份与回滚
================================================================================
  1) 逻辑快照（默认，必做）：UPDATE 前把**全表**五列旧值导出 JSON（≈0.2 MB，实测 205,794 B）
     到 `data/backups/stock_basic_cols_bak-<批次>.json`，结构
     `{"batch","db","columns":[...],"rows":[[...]]}`，**rows 的列序已对齐回滚 UPDATE 的参数序**。
     回滚 = 逐行 UPDATE 回旧值（幂等，可重复执行）：
         UPDATE stock_basic SET industry=?,market=?,list_date=?,total_share=?,float_share=?
         WHERE ts_code=?;        -- 参数 = json.load(快照)["rows"] 整行直接喂
     ⚠️ 自测抓到的坑：若快照列序写成 `ts_code` 在前，照文档直接喂 UPDATE 会**静默错位**
     （ts_code 被写进 industry 列，不报错）⇒ 故用 `columns` 键自描述 + rows 列序对齐。
     基线的旧值恒为 industry='' / market='' / list_date='' / total_share=0 / float_share=0。
  2) 物理备份（可选，`--physical-backup`）：`PRAGMA wal_checkpoint(TRUNCATE)` →
     SQLite `.backup` API 复制整库（≈2.5 GB，耗时/占盘，默认关闭）。
     ⚠️ **生产库 WAL 实测顶格 64 MiB**（67108864 B），`cp data/stock_tool.db` 会**丢掉
     WAL 里未合并的事务** ⇒ 物理备份**必须**走 `.backup` API 或先 checkpoint，**禁止裸 cp**。
     还原：停服务 → 删同名 `-wal` / `-shm` → 用备份文件覆盖主库。

================================================================================
🔢 归一规则（写死在本脚本，不用外部映射表）
================================================================================
  * `list_date`：tushare 给 8 位 `YYYYMMDD`（如 `19910403`）→ 归一为库内既有日期格式
    `YYYY-MM-DD`（`1991-04-03`）。已是带横杠格式则原样保留。
    **缺失留 `''`，绝不填当天日期**（会把「次新股分层」算错——163 只次新股指标缺口的老账）。
  * `industry`：tushare 是**单值字段**（全市场 110 个不同值，实测含 `|`/`,`/`/` 分隔符的票 = 0 只）
    ⇒ **无「一票多行业」归并问题**，直接原样取用，不做二次映射。空值 → 保留旧值。
  * `market`：取 tushare 原值，**不做前缀自算**（前缀表会漏 `920xxx` 新北交所段、`001/003` 主板段）。
    取值域硬断言 = {主板, 创业板, 科创板, 北交所}；实测分布 3195/1407/617/343 = 5562（100%）。
  * `float_share` / `total_share`：来自 `daily_basic`（**不在 `stock_basic`！**，详见下），单位 **万股**。
    当日无记录（停牌票）→ 逐只回退「最近一个有记录的交易日」取快照（股本变动频率远低于日频）。
  * 空值一律**不回写 0/空串**（避免用「0」覆盖掉已有值或把缺口伪装成有效值）。

================================================================================
🚨🚨 单位地雷：本次只补数据、**不修公式** ⇒ 补完即引入 100 倍静默错误
================================================================================
  `float_share` 单位 = **万股**（实测 600519.SH = 125008.1601 = 12.5 亿股 ✓）。
  `scripts/claude_factor_panel_v1.py` 第 22 行注释 / 第 125 行打印 / **第 172 行实际计算**：
      turnover = vol * 100 / float_share            # ❌ 把「万股」当「股」，偏大 100 倍
  正确口径（实测校准）：`turnover(%) = vol(手) / float_share(万股)`
      34801.42 / 125008.1601 = 0.27843%  ↔  daily_basic.turnover_rate = 0.2784 ✓
      旧式：34801.42 * 100 / 125008.1601 = 27.84  → 偏大 100 倍
  ⇒ 该脚本现状 `float_share` 全 0 → `.replace(0, np.nan)` → turnover 恒为 **NaN**（缺口一眼可见）。
    **一旦本脚本补上 float_share，turnover 立刻从 NaN 变成 100 倍错数——NaN 会喊，错数不会。**
  ⇒ **本次运行只做 UPDATE，不做该公式修复**（三处修复的 diff 预案发 DSH 主会话裁决中）。
    在 `claude_factor_panel_v1.py:172` 修好之前，**不要重跑该因子面板脚本**，否则 100 倍
    turnover 会静默进 IC 检验。本脚本在每次运行（含 dry-run）都会打印本告警。

  同批待修（同样只写预案、本脚本不碰）：
    * `backend/app/services/board_service.py:136` —— 把 `stock.market` 当**交易所后缀**喂 SECUCODE，
      现在没炸纯因该列恒为空串。**补上「主板」后 `'600519.主板'` 会让行业补齐全线静默失败**
      ⇒ 必须先改成永远 `_infer_market(stock.symbol)`。
    * `backend/app/services/ingest.py:38-43` —— UPDATE 分支只写 `name/industry/market`，漏
      `list_date`/股本 ⇒ 走既有链路的「幂等可重跑」是假象（本脚本直连 SQL，绕开该缺陷）。
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
# stderr 同口径：SystemExit(字符串) 的拒绝消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

CST = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[2]          # backend/scripts/x.py -> stock-tool/
DEFAULT_DB = ROOT / "data" / "stock_tool.db"
DEFAULT_SNAPSHOT_DIR = ROOT / "data" / "backups"
CACHE_JSON = ROOT / "data" / "reports" / "stock_basic_probe_20260911.json"  # 离线复算源（探查期冻结）

MARKET_DOMAIN = {"主板", "创业板", "科创板", "北交所"}
COLS = ("industry", "market", "list_date", "total_share", "float_share")

WARN_100X = """
================================================================================
🚨 告警 · 本次**不修复** `claude_factor_panel_v1.py` 的 turnover 100 倍公式
   该脚本 :172 `turnover = vol*100/float_share` 把「万股」当「股」；
   补上 float_share 后它从 NaN 变 100 倍错数（静默错误）。
   正确 = vol(手)/float_share(万股)。修好前勿重跑该面板脚本。
================================================================================
"""


# --------------------------------------------------------------------------- #
# 源数据获取
# --------------------------------------------------------------------------- #
def read_token() -> str:
    """读 tushare token。环境变量 > 项目根 .env > backend/.env。**绝不打印明文。**"""
    import os

    tok = (os.environ.get("TUSHARE_TOKEN") or os.environ.get("TS_TOKEN") or "").strip()
    if tok:
        return tok
    for p in (ROOT / ".env", ROOT / "backend" / ".env"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("tushare_token"):
                return line.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit("未找到 tushare token（环境变量 TUSHARE_TOKEN / .env 的 tushare_token 均无）")


def fetch_live(trade_date: str | None) -> dict:
    """两次 API 调用：stock_basic（静态三列）+ daily_basic（股本两列，含停牌回退）。"""
    import tushare as ts

    ts.set_token(read_token())
    pro = ts.pro_api()

    print("[API] stock_basic(list_status=L) …")
    df_basic = pro.stock_basic(
        exchange="", list_status="L",
        fields="ts_code,symbol,name,industry,market,list_date",
    )
    if df_basic is None or df_basic.empty:
        raise SystemExit("stock_basic 返回空")

    if trade_date is None:                                    # 最近交易日由 daily_basic 反查
        cal = pro.trade_cal(exchange="SSE", end_date=datetime.now(CST).strftime("%Y%m%d"),
                            is_open="1", fields="cal_date")
        trade_date = sorted(cal["cal_date"])[-1]

    print(f"[API] daily_basic(trade_date={trade_date}) …")
    df_daily = pro.daily_basic(
        trade_date=trade_date,
        fields="ts_code,trade_date,total_share,float_share",
    )

    daily = {r["ts_code"]: r for r in df_daily.to_dict("records")}
    have = set(daily)

    # 停牌票回退：逐只拉最近有记录的交易日（多 ts_code+日期区间那种写法实测返回 0 行，不可用）
    missing = sorted(set(df_basic["ts_code"]) - have)
    fallback: dict[str, dict] = {}
    if missing:
        print(f"[API] {len(missing)} 只当日无记录，逐只回退最后记录 …")
        start = (datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=40)).strftime("%Y%m%d")
        for code in missing:
            try:
                d = pro.daily_basic(ts_code=code, start_date=start, end_date=trade_date,
                                    fields="ts_code,trade_date,total_share,float_share")
                if d is not None and not d.empty:
                    d = d.sort_values("trade_date")
                    fallback[code] = d.to_dict("records")[-1]
            except Exception as exc:                          # noqa: BLE001
                print(f"    ⚠️ {code} 回退失败: {exc}")
            time_sleep()
    return {
        "stock_basic_rows": df_basic.to_dict("records"),
        "daily_basic_rows": list(daily.values()),
        "suspended_fallback": fallback,
        "trade_date": trade_date,
    }


def time_sleep() -> None:
    """tushare 2000 积分档限频保护。"""
    import time

    time.sleep(0.4)


def load_cache(path: Path) -> dict:
    """离线复算：读探查期冻结的 API 原始返回（dry-run 自测不烧配额、可复现）。

    该 JSON 由只读探查落盘，`suspended_fallback` 是 `{note, multi_ts_code_form_returned_rows,
    fallback{ts_code: rec}}` 的包装结构（实测：多 ts_code + 日期区间那种写法返回 0 行，
    12 只停牌票是逐只拉出来的）→ 这里摊平成 `{ts_code: rec}`，与 fetch_live 同构。
    """
    d = json.loads(path.read_text(encoding="utf-8"))
    fb = d.get("suspended_fallback") or {}
    if isinstance(fb, dict) and "fallback" in fb:
        fb = fb["fallback"] or {}
    d["suspended_fallback"] = fb
    d["trade_date"] = (d.get("daily_basic_rows") or [{}])[0].get("trade_date", "?")
    return d


# --------------------------------------------------------------------------- #
# 归一 + 计划
# --------------------------------------------------------------------------- #
def norm_list_date(v) -> str:
    """8 位 YYYYMMDD → YYYY-MM-DD；已是带横杠则原样；其余（空/异常）→ ''。"""
    s = str(v or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    return ""


def _num(v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return f if f > 0 else 0.0


def build_plan(con: sqlite3.Connection, src: dict) -> tuple[list[tuple], dict]:
    """产出 UPDATE 计划。返回 (rows, stats)；rows 只含**确有差异**的行。"""
    sb = {r["ts_code"]: r for r in src["stock_basic_rows"]}
    daily = {r["ts_code"]: r for r in src["daily_basic_rows"]}
    fallback = src.get("suspended_fallback") or {}

    cur = con.execute(
        "SELECT ts_code, industry, market, list_date, total_share, float_share FROM stock_basic"
    ).fetchall()

    rows, stats = [], {"total": len(cur), "no_src": 0, "unchanged": 0, "fallback_used": 0,
                       "bad_market": [], "empty_industry": 0, "only_share": 0,
                       "pred": [0, 0, 0, 0, 0]}         # 写完后的预测非空数（非空串/非零口径）

    def _tally(ind, mkt, ld, ts, fs) -> None:
        p = stats["pred"]
        for i, ok in enumerate((bool(ind), bool(mkt), bool(ld), ts > 0, fs > 0)):
            p[i] += int(ok)

    for ts_code, o_ind, o_mkt, o_ld, o_ts, o_fs in cur:
        s = sb.get(ts_code)
        if s is None:                                   # 库里有、源里没有（退市/停牌摘牌）→ 不动
            stats["no_src"] += 1
            _tally(o_ind, o_mkt, o_ld, _num(o_ts), _num(o_fs))
            continue

        ind = str(s.get("industry") or "").strip() or str(o_ind or "")
        mkt = str(s.get("market") or "").strip()
        if mkt and mkt not in MARKET_DOMAIN:
            stats["bad_market"].append((ts_code, mkt))
            mkt = str(o_mkt or "")                      # 域外值拒写，保留旧值
        elif not mkt:
            mkt = str(o_mkt or "")
        ld = norm_list_date(s.get("list_date")) or str(o_ld or "")
        if not ind:
            stats["empty_industry"] += 1

        d = daily.get(ts_code)
        if d is None:
            d = fallback.get(ts_code) or {}
            if d:
                stats["fallback_used"] += 1
        new_ts, new_fs = _num(d.get("total_share")), _num(d.get("float_share"))
        new_ts = new_ts or _num(o_ts)                   # 源缺 → 不用 0 覆盖已有值
        new_fs = new_fs or _num(o_fs)

        if (ind, mkt, ld, new_ts, new_fs) == (o_ind or "", o_mkt or "", o_ld or "",
                                              _num(o_ts), _num(o_fs)):
            stats["unchanged"] += 1
            _tally(ind, mkt, ld, new_ts, new_fs)
            continue
        _tally(ind, mkt, ld, new_ts, new_fs)
        rows.append((ind, mkt, ld, new_ts, new_fs, ts_code))
    stats["to_update"] = len(rows)
    return rows, stats


# --------------------------------------------------------------------------- #
# 自证输出
# --------------------------------------------------------------------------- #
def coverage(con: sqlite3.Connection) -> tuple:
    """非空率 —— ⚠️ **必须用「非空串 / 非零」口径**：四列都没有 NULL，
    `IS NOT NULL` 恒返回 100%，是假象（探查报告已实证）。"""
    return con.execute(
        "SELECT COUNT(*),"
        " SUM(CASE WHEN industry  IS NOT NULL AND industry <>'' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN market    IS NOT NULL AND market   <>'' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN list_date IS NOT NULL AND list_date<>'' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN float_share > 0 THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN total_share > 0 THEN 1 ELSE 0 END)"
        " FROM stock_basic"
    ).fetchone()


def print_coverage(tag: str, row: tuple) -> None:
    n = row[0]
    names = ("industry非空串", "market非空串", "list_date非空串", "float_share>0", "total_share>0")
    print(f"[{tag}] 行数 {n}")
    for name, v in zip(names, row[1:]):
        v = v or 0
        print(f"    {name:<18} {v:>5} / {n}  = {v / n * 100:6.2f}%")


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description="stock_basic 五列源数据补全（默认 dry-run，不写库）")
    ap.add_argument("--apply", action="store_true", help="真写库；不给则强制 mode=ro 只读")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="目标库（默认生产库；测试库用 --db")
    ap.add_argument("--from-cache", metavar="JSON", nargs="?", const=str(CACHE_JSON),
                    help=f"离线复算源（默认 {CACHE_JSON.relative_to(ROOT)}），不调 API")
    ap.add_argument("--trade-date", default=None, help="股本快照交易日 YYYYMMDD（默认最近交易日）")
    ap.add_argument("--snapshot-dir", default=str(DEFAULT_SNAPSHOT_DIR))
    ap.add_argument("--physical-backup", action="store_true",
                    help="额外做整库 .backup（checkpoint(TRUNCATE) + .backup API，≈2.5 GB）")
    ap.add_argument("--sample", type=int, default=5, help="dry-run 打印的样例行数")
    args = ap.parse_args()

    db = Path(args.db)
    if not db.exists():
        raise SystemExit(f"库不存在：{db}")

    # —— 连接：**不给 --apply 就一定只读**（URI mode=ro，物理上写不了）——
    if args.apply:
        con = sqlite3.connect(str(db))
    else:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    con.execute("PRAGMA busy_timeout=10000")

    mode = "✅ APPLY（写库）" if args.apply else "🔒 DRY-RUN（mode=ro，不写库）"
    print("=" * 78)
    print(f"stock_basic 源数据补全 · {mode}")
    print(f"库：{db}  ({db.stat().st_size:,} B)")
    print("=" * 78)
    print_coverage("改前", coverage(con))

    src = load_cache(Path(args.from_cache)) if args.from_cache else fetch_live(args.trade_date)
    print(f"[源] stock_basic {len(src['stock_basic_rows'])} 行 | "
          f"daily_basic {len(src['daily_basic_rows'])} 行 | "
          f"停牌回退 {len(src.get('suspended_fallback') or {})} 只 | "
          f"trade_date={src.get('trade_date')}")

    rows, st = build_plan(con, src)
    print(f"[计划] 库内 {st['total']} 行 → 待更新 {st['to_update']} | 无变化 {st['unchanged']} | "
          f"源缺失跳过 {st['no_src']} | 停牌回退 {st['fallback_used']}")
    if st["bad_market"]:
        print(f"    ⚠️ market 域外值 {len(st['bad_market'])} 个（已拒写）：{st['bad_market'][:5]}")
    if st["empty_industry"]:
        print(f"    ⚠️ 源 industry 为空 {st['empty_industry']} 只（保留旧值，不猜测填充）")

    for r in rows[: args.sample]:
        print(f"    {r[5]}: industry={r[0]!r} market={r[1]!r} list_date={r[2]!r} "
              f"total_share={r[3]} float_share={r[4]}")

    n = st["total"]
    print("[预测·写后非空率]（非空串/非零口径，IS NOT NULL 恒 100% 是假象）")
    for name, v in zip(("industry非空串", "market非空串", "list_date非空串",
                        "float_share>0", "total_share>0"), st["pred"]):
        print(f"    {name:<18} {v:>5} / {n}  = {v / n * 100:6.2f}%")

    if not args.apply:
        print(WARN_100X)
        print("🔒 dry-run 结束：**未写任何数据**、未 checkpoint、未备份。加 --apply 才落库。")
        con.close()
        return

    # ---------------- 以下仅 --apply 路径 ----------------
    batch = datetime.now(CST).strftime("%Y%m%d-%H%M%S")
    snap = Path(args.snapshot_dir) / f"stock_basic_cols_bak-{batch}.json"
    snap.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ 快照列序必须 = 回滚 UPDATE 的参数序（industry..float_share, ts_code）。
    #    自测抓到过反例：列序写成 ts_code 在前、照文档直接喂 UPDATE ⇒ ts_code 被写进 industry 列，
    #    **静默错位、不报错**。故快照自带 `columns` 键自描述，rows 可直接 executemany。
    old = con.execute(
        "SELECT industry, market, list_date, total_share, float_share, ts_code FROM stock_basic"
    ).fetchall()
    snap.write_text(
        json.dumps({"batch": batch, "db": str(db),
                    "columns": ["industry", "market", "list_date", "total_share", "float_share",
                                "ts_code"],
                    "rows": old}, ensure_ascii=False),
        encoding="utf-8")
    print(f"[备份] 逻辑快照 {snap}  ({snap.stat().st_size:,} B, {len(old)} 行)")
    print("       回滚 = executemany('UPDATE stock_basic SET industry=?,market=?,list_date=?,"
          "total_share=?,float_share=? WHERE ts_code=?', json.load(快照)['rows'])  ← rows 列序已对齐")

    if args.physical_backup:
        # WAL 实测顶格 64 MiB：裸 cp 主文件会丢未合并事务 ⇒ checkpoint + .backup API
        busy, wl, ck = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        print(f"[备份] wal_checkpoint(TRUNCATE) busy={busy} wal={wl}→{ck}")
        if busy:
            raise SystemExit("checkpoint 被占用（busy=1），已有读者/写者，中止写库")
        phys = Path(args.snapshot_dir) / f"stock_tool_pre_basicfill-{batch}.db"
        dst = sqlite3.connect(str(phys))
        con.backup(dst)                       # ← .backup API，WAL 安全
        dst.close()
        print(f"[备份] 物理备份 {phys}  ({phys.stat().st_size:,} B)")

    try:
        con.execute("BEGIN IMMEDIATE")
        con.executemany(
            "UPDATE stock_basic SET industry=?, market=?, list_date=?, total_share=?, float_share=? "
            "WHERE ts_code=?", rows)
        con.commit()
    except Exception:
        con.rollback()
        raise
    print(f"[写入] 已提交 {len(rows)} 行")

    print_coverage("改后", coverage(con))
    print(WARN_100X)
    print(f"[重跑自证] 再跑一次本脚本，'待更新' 应为 0（幂等）；快照 {snap}")
    con.close()


if __name__ == "__main__":
    main()
