# -*- coding: utf-8 -*-
"""E6 验收 · 冻结态「态不得漂」**阴性判据** + **阳性对照** —— 派单 `20260919-2326`（DSH · P2）

== 判据（阴性 · 核心）==
**同一冻结态、同一交易日**，在**两个不同评估时刻**各调一次 `regime_service.get_market_state(date)`
⇒ 返回值**逐字段相等**（至少含 `state` / `limit_up` / `adv_dec` / `p25` / `p75` / `window_n` / `data_as_of`）。

**它为什么能证伪**（派单 §一）：`_frozen_state()` 锁的是**库内容**（母本 md5 `b01d558ac646`）
⇒ 库内容固定 ⇒ 判态输入固定 ⇒ **冻结态下态本不该漂**。
若仍漂，则漂移源**不在库内**（时钟 / 进程缓存 / 网络），件⑬ 的归因面要再改。

== 阳性对照（必须有区分力 · `v1.8.19①/③`）==
把冻结母本换成一个「**库内容会变**」的可写小副本（从母本复制最近 300 个交易日的 `kline_daily`），
在**两次调用之间**改副本内某日行情 ⇒ **判据必须失败**。若两态仍相等 ⇒ 判据没有区分力 ⇒ 本件判 FAIL。

== 两个实现要点 ==
1. **两次调用必须走两个独立进程**（`--probe` 子进程模式）：既模拟「两个评估时刻」，
   又排除 `lru_cache` / Session 级进程内缓存这类**假阴性**来源。
2. **只读口径**：阴性侧一律 `mode=ro&uri=true`（冻结母本 2.6 GB，禁写）；
   阳性侧才用可写副本，且副本落 `00-Inbox\\Drafts\\`（与库同卷 + 非权威目录 · `v1.8.31①`）。**用完即删**（`v1.8.30③`）。

== 用法 ==
  python frontend/e2e/frozen_state_drift_check.py              # 阴性 + 阳性（完整判据）
  python frontend/e2e/frozen_state_drift_check.py --negative-only
  python frontend/e2e/frozen_state_drift_check.py --selftest   # 反例测试判据自身（必假输入 ⇒ 必须 FAIL）
  python frontend/e2e/frozen_state_drift_check.py --keep-copy  # 保留阳性副本（排查用，默认删）

退出码：0 = 阴性通过 **且** 阳性按预期失败（判据有区分力）；1 = 任一不成立；2 = 前置缺失。
"""
import argparse
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))                     # …\stock-tool
BACKEND = os.path.join(ROOT, "backend")
PY = os.path.join(BACKEND, ".venv", "Scripts", "python.exe")      # 后端 venv（import app.* 用）
FROZEN_DIR = os.path.join(ROOT, "logs_e2e", "frozen")
MASTER = os.path.join(FROZEN_DIR, "e6-frozen.db")
STATE_JSON = os.path.join(FROZEN_DIR, "state.json")
DRAFTS = r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts"          # 临时件落点（同卷 + 非权威）
SENTINEL = "@@JSON@@"                                              # 子进程 stdout 可能混入后端日志

# 派单 §二.1 点名的 7 个字段（**至少**这些必须逐字段相等；实际比较取全字段，更严）
NAMED_FIELDS = ("state", "limit_up", "adv_dec", "p25", "p75", "window_n", "data_as_of")


# ---------------------------------------------------------------------------
# 子进程侧：探一次 get_market_state（独立进程 = 独立「评估时刻」）
# ---------------------------------------------------------------------------
def _run_probe(db_url: str, date: str | None, timeout: int = 900) -> dict:
    cmd = [PY, os.path.abspath(__file__), "--probe", "--db-url", db_url]
    if date:
        cmd += ["--date", date]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("probe 子进程退出码 %s\n%s\n%s" % (p.returncode, p.stdout[-2000:], p.stderr[-2000:]))
    hit = [ln for ln in p.stdout.splitlines() if ln.startswith(SENTINEL)]
    if not hit:
        raise RuntimeError("probe 子进程没吐哨兵行；stdout 尾部：\n%s" % p.stdout[-2000:])
    out = json.loads(hit[-1][len(SENTINEL):])
    out["_elapsed_s"] = round(time.time() - t0, 2)
    return out


def _probe_mode(args) -> int:
    """子进程入口：设 DATABASE_URL → import 后端 → 调一次 → 打印哨兵 + JSON。"""
    os.environ["DATABASE_URL"] = args.db_url
    sys.path.insert(0, BACKEND)
    try:
        from app.services.regime_service import get_market_state
    except Exception as exc:                                     # 前置缺失要看得见，不静默
        print("probe 导入后端失败：%r" % (exc,), file=sys.stderr)
        return 2
    kw = {"date": args.date} if args.date else {}
    print(SENTINEL + json.dumps(get_market_state(**kw), ensure_ascii=False, default=str))
    return 0


# ---------------------------------------------------------------------------
# 判据本体（纯函数 · 可被 --selftest 反例测试）
# ---------------------------------------------------------------------------
def diff_fields(a: dict, b: dict) -> list:
    """逐字段比较；返回 [(字段, a 值, b 值)]。空列表 = 判据通过。"""
    diffs = []
    for k in sorted(set(a) | set(b)):
        if k.startswith("_"):                                    # 剔除本脚本自己加的诊断键
            continue
        if a.get(k) != b.get(k):
            diffs.append((k, a.get(k), b.get(k)))
    return diffs


def named_mismatch(diffs: list) -> list:
    """差异里落在派单点名字段上的那些（FAIL 报告要先看这 7 个）。"""
    return [d for d in diffs if d[0] in NAMED_FIELDS]


def _ro_url(path: str) -> str:
    """SQLAlchemy + Windows：URI 形式传 mode=ro（反斜杠会破坏 file: URL ⇒ 必须 as_posix）。"""
    return "sqlite:///file:%s?mode=ro&uri=true" % path.replace("\\", "/")


def _rw_url(path: str) -> str:
    return "sqlite:///%s" % path.replace("\\", "/")


# ---------------------------------------------------------------------------
# 阳性对照：造一个「内容会变」的可写小副本（只复制 kline_daily 最近 N 个交易日 + 空策略表）
# ---------------------------------------------------------------------------
def make_mutable_copy(master: str, dst: str, days: int = 300) -> dict:
    """从冻结母本复制出一个可写小副本。

    为什么需要它：母本 2.6 GB 且**必须只读**，而阳性对照要「改库内某日行情」。
    为什么复制两份表就够：`get_market_state` 只读 `kline_daily`（日频聚合）
    与 `strategy_evolution`（自适应窗口锚）；后者给**空表** ⇒ `adaptive_window_start()`
    返回 None ⇒ 自动回退固定窗口（最近 `DEFAULT_WINDOW+10 = 260` 个交易日）⇒ 300 日余量充足。
    """
    if os.path.exists(dst):
        os.remove(dst)
    con = sqlite3.connect("file:%s?mode=rwc" % dst.replace("\\", "/"), uri=True)
    try:
        con.execute("ATTACH DATABASE ? AS src", ("file:%s?mode=ro" % master.replace("\\", "/"),))
        con.execute("""CREATE TABLE kline_daily AS
                       SELECT * FROM src.kline_daily
                       WHERE trade_date >= (SELECT MIN(trade_date) FROM (
                           SELECT DISTINCT trade_date FROM src.kline_daily
                           ORDER BY trade_date DESC LIMIT ?))""", (days,))
        # 空表（只要结构）：让 adaptive_window_start() 走「表在、无数据 ⇒ None」
        con.execute("CREATE TABLE strategy_evolution AS SELECT * FROM src.strategy_evolution WHERE 0")
        con.commit()
        n = con.execute("SELECT COUNT(*) FROM kline_daily").fetchone()[0]
        dmin, dmax = con.execute("SELECT MIN(trade_date), MAX(trade_date) FROM kline_daily").fetchone()
    finally:
        con.close()
    return {"bytes": os.path.getsize(dst), "rows": n, "date_min": dmin, "date_max": dmax}


def mutate_one_day(db_path: str, day: str) -> int:
    """把某交易日的涨跌幅整体取反 ⇒ 该日涨停家数归 0、涨跌家数互换 ⇒ 判态/分位必变。

    返回受影响行数（0 = 这一天在副本里没有行 ⇒ 阳性对照会失去意义，须报错）。
    """
    con = sqlite3.connect(db_path)
    try:
        cur = con.execute("UPDATE kline_daily SET pct_chg = -ABS(pct_chg) WHERE trade_date = ?", (day,))
        con.commit()
        return cur.rowcount
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 前置检查
# ---------------------------------------------------------------------------
def precheck() -> dict:
    if not os.path.exists(PY):
        print("[前置缺失] 后端 venv 不存在：%s" % PY)
        sys.exit(2)
    if not os.path.exists(MASTER):
        print("[前置缺失] 冻结母本不存在：%s" % MASTER)
        sys.exit(2)
    st = {}
    if os.path.exists(STATE_JSON):
        st = json.load(open(STATE_JSON, encoding="utf-8"))
    return st


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="E6 冻结态「态不得漂」判据 + 阳性对照")
    ap.add_argument("--probe", action="store_true", help="子进程模式（内部用）")
    ap.add_argument("--db-url", help="子进程模式：DATABASE_URL")
    ap.add_argument("--date", help="评估交易日（默认取库内最新可用）")
    ap.add_argument("--negative-only", action="store_true", help="只跑阴性判据，不造阳性副本")
    ap.add_argument("--selftest", action="store_true", help="反例测试判据自身（必假输入 ⇒ 必须 FAIL）")
    ap.add_argument("--keep-copy", action="store_true", help="保留阳性副本")
    args = ap.parse_args()

    if args.probe:
        return _probe_mode(args)

    if args.selftest:
        return _selftest()

    st = precheck()
    frozen_state = st.get("frozenState", "?")
    print("冻结态 = %s（母本 md5 前 12 位 · 来自 state.json）" % frozen_state)
    print("母本   = %s（%.2f GB，只读 mode=ro）" % (MASTER, os.path.getsize(MASTER) / 2**30))
    fails = []

    # ---- 阴性判据 --------------------------------------------------------
    url_ro = _ro_url(MASTER)
    first = _run_probe(url_ro, args.date)                       # 探 1：拿基准交易日
    date = args.date or first.get("data_as_of")
    print("\n=== 阴性判据：同一冻结态 · 同一交易日 %s · 两个评估时刻 ===" % date)
    a = _run_probe(url_ro, date)
    time.sleep(1.0)                                             # 拉开两个评估时刻
    b = _run_probe(url_ro, date)
    for k in NAMED_FIELDS:
        print("  %-12s a=%-12s b=%-12s %s" % (k, a.get(k), b.get(k), "OK" if a.get(k) == b.get(k) else "**差异**"))
    d = diff_fields(a, b)
    if d:
        nm = named_mismatch(d)
        fails.append("阴性判据失败：冻结态下态仍漂 ⇒ 漂移源不在库内。逐字段差异：%s" % (d,))
        print("[FAIL] 差异 %d 处（其中点名字段 %d 处）：%s" % (len(d), len(nm), d))
        print("       两次调用耗时 a=%.2fs b=%.2fs" % (a["_elapsed_s"], b["_elapsed_s"]))
    else:
        print("[PASS] 全字段逐字段相等（含点名的 %d 个）；a=%.2fs b=%.2fs"
              % (len(NAMED_FIELDS), a["_elapsed_s"], b["_elapsed_s"]))

    # ---- 阳性对照 --------------------------------------------------------
    if args.negative_only:
        print("\n[跳过] 阳性对照（--negative-only）")
    else:
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        copy_db = os.path.join(DRAFTS, "r271-drift-copy-%s.db" % ts)
        print("\n=== 阳性对照：可写副本 + 两次调用之间改库内行情 ===")
        info = make_mutable_copy(MASTER, copy_db)
        print("  副本 = %s ｜ %.1f MB ｜ %d 行 ｜ %s ~ %s"
              % (copy_db, info["bytes"] / 2**20, info["rows"], info["date_min"], info["date_max"]))
        try:
            url_rw = _rw_url(copy_db)
            c = _run_probe(url_rw, date)
            n = mutate_one_day(copy_db, date)
            print("  阳性动作：UPDATE kline_daily SET pct_chg = -ABS(pct_chg) WHERE trade_date='%s' ⇒ %d 行" % (date, n))
            if n == 0:
                fails.append("阳性对照无对象：副本内 %s 无行 ⇒ 对照失去意义（不是判据通过）" % date)
                print("[FAIL] 副本内该交易日无行 ⇒ 对照无效")
            else:
                e = _run_probe(url_rw, date)
                d2 = diff_fields(c, e)
                print("  改动前 state=%s limit_up=%s ｜ 改动后 state=%s limit_up=%s"
                      % (c.get("state"), c.get("limit_up"), e.get("state"), e.get("limit_up")))
                if d2:
                    print("[PASS] 判据按预期失败（差异 %d 处：%s）⇒ 有区分力" % (len(d2), [x[0] for x in d2]))
                else:
                    fails.append("阳性对照失败：库内容已改而判据仍判「相等」⇒ 判据没有区分力")
                    print("[FAIL] 库内容已改，判据却仍相等 ⇒ 恒真判据")
        finally:
            if args.keep_copy:
                print("  [保留] 副本未删（--keep-copy）：%s" % copy_db)
            else:
                if os.path.exists(copy_db):
                    os.remove(copy_db)
                print("  [已删] 临时副本：%s" % copy_db)

    print("\n=== 结论 ===")
    if fails:
        for f in fails:
            print("[FAIL] %s" % f)
        return 1
    print("[ALL PASS] 阴性：冻结态下态不漂；阳性：改库内容后判据按预期报差异")
    return 0


def _selftest() -> int:
    """反例测试（`#150①`）：判据必须能给「已知必假」的输入报出差异，否则当场废弃。"""
    base = {"state": "冰点", "limit_up": 30, "adv_dec": 0.9, "p25": 20.0, "p75": 40.0,
            "window_n": 250, "data_as_of": "2026-08-28"}
    ok = True

    if diff_fields(base, dict(base)) == []:
        print("[反例①] 相同输入 ⇒ 无差异 PASS")
    else:
        print("[反例①] 相同输入却报差异 ⇒ 判据恒假 FAIL"); ok = False

    mut = dict(base); mut["limit_up"] = 31
    d = diff_fields(base, mut)
    if [x[0] for x in d] == ["limit_up"]:
        print("[反例②] 仅 limit_up 差 1 ⇒ 恰好命中 1 字段 PASS")
    else:
        print("[反例②] 必假输入未被正确识别 ⇒ 无区分力 FAIL：%s" % (d,)); ok = False

    mut2 = dict(base); mut2["state"] = "高潮"; mut2["data_as_of"] = "2026-08-27"
    d2 = diff_fields(base, mut2)
    if len(d2) == 2 and len(named_mismatch(d2)) == 2:
        print("[反例③] 点名字段两处不同 ⇒ 两处都被点出 PASS")
    else:
        print("[反例③] 点名字段统计不对 FAIL：%s" % (d2,)); ok = False

    print("[selftest] %s" % ("全部符合预期" if ok else "有 FAIL —— 判据须重写"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
