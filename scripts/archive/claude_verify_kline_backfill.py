# -*- coding: utf-8 -*-
"""验收：K 线补拉「缺口优先 + 中断可续」（P1 单 `20260924-2255-dsh-claude-kline-backfill-order-fix`）。

为什么要隔离栈：验收要**人为删掉今日 K 线行**造缺口，而生产库只读 ⇒ 全程用
`STOCKTOOL_DATA_DIR` / `STOCKTOOL_LOG_DIR` 指到 `_tmp/claude-2255-iso/`，
生产 `data/stock_tool.db` 只以 `mode=ro` ATTACH 读，**不写一个字节**。

实验 A（§四.1 · 优先级）：删掉 8 只（3×688 + 3×920 + 2×主板）今日行 ⇒ 跑一次补拉
  ⇒ 断言「前 8 次取数 = 这 8 只，且 688 在前、920 次之」＋ 补前后计数。
实验 B（§四.2 · 中断可续）：删掉 20 只今日行 ⇒ 起子进程跑到一半**强杀** ⇒ 重跑
  ⇒ 断言「同交易日内从剩余继续（游标 > 0），且最终缺口归零」。

用法：
    cd G:/workagent1/stock-tool/backend
    .venv/Scripts/python.exe scripts/claude_verify_kline_backfill.py --phase all
"""
import argparse
import datetime as dt
import functools
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]       # backend/
sys.path.insert(0, str(BACKEND))                    # 直接以 `python scripts/xx.py` 跑时需手动入路径
ROOT = BACKEND.parent                               # stock-tool/
ISO = ROOT / "_tmp" / "claude-2255-iso"
PROD_DB = ROOT / "data" / "stock_tool.db"
ISO_DB = ISO / "data" / "stock_tool.db"
REC = ISO / "data" / "fetched.jsonl"
def log_path() -> Path:
    """隔离栈当天的 data 日志。

    ⚠ 别拼 `data-{isoformat()}.log`：logging 侧用的是 `%Y%m%d`（`data-20260924.log`），
    带横线的名字**根本不存在** ⇒ `exists()=False`、读出来恒空，而判据会「静默不命中」
    （本脚本初版就栽在这：三处断言全 false，看着像功能没生效，其实是路径写错）。
    """
    files = sorted((ISO / "logs").glob("data-*.log"))
    return files[-1] if files else ISO / "logs" / "data.log"


# ⚠ 必须在 import app.* 之前置好：app.core.config 在导入时即读取这两个变量决定落点
os.environ["STOCKTOOL_DATA_DIR"] = str(ISO / "data")
os.environ["STOCKTOOL_LOG_DIR"] = str(ISO / "logs")
os.environ["STOCKTOOL_CONSOLE"] = "0"               # 日志只进分类文件，stdout 留给报告

TODAY = dt.date.today().isoformat()


# ── 记录器：把每次真实取数按调用顺序写进 jsonl（只观测，不改行为）────────────────
def install_recorder() -> None:
    from app.collectors.akshare_adapter import AkshareAdapter

    orig = AkshareAdapter.get_kline_daily

    @functools.wraps(orig)
    def wrapper(self, symbol, *a, **kw):
        with open(REC, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": dt.datetime.now().strftime("%H:%M:%S"), "symbol": symbol}) + "\n")
        return orig(self, symbol, *a, **kw)

    AkshareAdapter.get_kline_daily = wrapper


def recorded() -> list[str]:
    if not REC.exists():
        return []
    return [json.loads(x)["symbol"] for x in REC.read_text(encoding="utf-8").splitlines() if x.strip()]


# ── 隔离库：schema 用本仓模型建，数据从生产库只读 ATTACH 挑行拷 ────────────────
def _copy(prod: sqlite3.Connection, iso: sqlite3.Connection, table: str, where: str, params: list) -> int:
    """按「两库列名交集」显式列名拷行（不靠列序，防生产库曾 ALTER 过列）。

    不用 ATTACH：`ATTACH 'file:...?mode=ro'` 需要 URI 开关，Python 的 uri=True 不作用于
    ATTACH ⇒ 会退化成「可写打开生产库」。两条独立连接（生产 connection 本身 mode=ro）更稳。
    """
    cols = [r[1] for r in iso.execute(f"PRAGMA table_info({table})")]
    src = {r[1] for r in prod.execute(f"PRAGMA table_info({table})")}
    cols = [c for c in cols if c in src]
    cl = ",".join(cols)
    rows = prod.execute(f"SELECT {cl} FROM {table} WHERE {where}", params).fetchall()
    iso.executemany(f"INSERT INTO {table} ({cl}) VALUES ({','.join('?' * len(cols))})", rows)
    return len(rows)


def build_fixture(gap_codes: list[str], n_other: int) -> dict:
    """重建隔离栈：prev 日行给所有样本，today 行给「非缺口」样本 ⇒ 缺口是构造出来的。

    ⚠ 不整删 `logs/`：本进程的日志句柄常驻占用该文件，Windows 下删不掉（rmtree 静默失败后
    `mkdir` 反而报 FileExistsError）。只清 `data/`（库 + 进度盘 + 记录 jsonl）。
    """
    for m in ("app.models",):                        # 触发全部模型注册，create_all 才有全表
        __import__(m)
    from app.core.database import Base, engine

    # 先放连接再删文件：Windows 下句柄未释放 ⇒ unlink 静默失败 ⇒ 上一轮的行还在
    # ⇒ 本轮 create_all 变 no-op、INSERT 撞 UNIQUE（本脚本实测栽过一次）。
    engine.dispose()
    for p in list((ISO / "data").glob("*")) if (ISO / "data").exists() else []:
        try:
            p.unlink()
        except OSError:
            pass
    (ISO / "data").mkdir(parents=True, exist_ok=True)
    (ISO / "logs").mkdir(parents=True, exist_ok=True)
    # 连 -wal/-shm 一起查：只删主库留下 -wal，SQLite 会把旧行回放到同名新库（同族陷阱）
    leftover = [p.name for p in (ISO / "data").glob("stock_tool.db*")]
    assert not leftover, f"隔离库未清干净（句柄未释放？）：{leftover}"

    Base.metadata.create_all(engine)
    engine.dispose()

    prod = sqlite3.connect(f"file:{PROD_DB.as_posix()}?mode=ro", uri=True)
    prev = prod.execute(
        "SELECT max(trade_date) FROM kline_daily WHERE trade_date<?", (TODAY,)
    ).fetchone()[0]
    have = {r[0] for r in prod.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (TODAY,))}
    act = sorted(
        r[0] for r in prod.execute("SELECT ts_code FROM stock_basic WHERE is_active=1")
    )
    prod.close()

    kc = [c for c in act if c.split(".")[0].startswith(("688", "689")) and c in have][:3]
    bj = [c for c in act if c.endswith(".BJ") and c in have][:3]
    taken = set(kc) | set(bj)
    other = [c for c in act if c not in taken and c in have][: n_other + 8]
    allc = kc + bj + other
    assert len(kc) == 3 and len(bj) == 3, f"样本不足：kc={len(kc)} bj={len(bj)}"
    assert all(g in allc for g in gap_codes), "缺口码不在样本内"

    con = sqlite3.connect(ISO_DB)
    prod = sqlite3.connect(f"file:{PROD_DB.as_posix()}?mode=ro", uri=True)
    ph = ",".join("?" * len(allc))
    _copy(prod, con, "stock_basic", f"ts_code IN ({ph})", allc)
    _copy(prod, con, "kline_daily", f"ts_code IN ({ph}) AND trade_date=?", allc + [prev])
    non_gap = [c for c in allc if c not in set(gap_codes)]
    ph2 = ",".join("?" * len(non_gap))
    _copy(prod, con, "kline_daily", f"ts_code IN ({ph2}) AND trade_date=?", non_gap + [TODAY])
    con.commit()
    con.close()
    prod.close()
    return {"prev": prev, "kc": kc, "bj": bj, "other": other, "all": allc}


def counts() -> tuple[int, int, list[str]]:
    """隔离库读数：(今日有行数, 活跃数, 今日缺口码)。"""
    con = sqlite3.connect(ISO_DB)
    n = con.execute("SELECT count(*) FROM kline_daily WHERE trade_date=?", (TODAY,)).fetchone()[0]
    act = [r[0] for r in con.execute("SELECT ts_code FROM stock_basic WHERE is_active=1")]
    have = {r[0] for r in con.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (TODAY,))}
    con.close()
    return n, len(act), sorted(c for c in act if c not in have)


def run_backfill(child: bool = False, timeout: int = 900) -> dict:
    """真实入口（含锁）：fetch_daily_kline_safe(incremental_days=5, require_today=True)。"""
    if child:
        from app.services.fetch_service import fetch_daily_kline_safe

        return fetch_daily_kline_safe(incremental_days=5, require_today=True)
    p = subprocess.run(
        [sys.executable, __file__, "--child"], capture_output=True, text=True,
        timeout=timeout, encoding="utf-8", errors="replace",
    )
    for line in (p.stdout or "").splitlines():
        if line.startswith("{RESULT}"):
            return json.loads(line[len("{RESULT}"):])
    return {"error": "子进程未产出结果", "stdout": (p.stdout or "")[-800:], "stderr": (p.stderr or "")[-800:]}


# ── 实验 A：缺口优先 ─────────────────────────────────────────────────────────
def phase_a() -> dict:
    from app.services.fetch_service import _gap_rank

    # 缺口集：3×688 + 3×920 + 2×主板（与单 §四.1 的「含至少 3 只 688 + 3 只 920」对齐）
    con = sqlite3.connect(f"file:{PROD_DB.as_posix()}?mode=ro", uri=True)
    have = {r[0] for r in con.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (TODAY,))}
    act = sorted(r[0] for r in con.execute("SELECT ts_code FROM stock_basic WHERE is_active=1"))
    con.close()
    kc = [c for c in act if c.split(".")[0].startswith(("688", "689")) and c in have][:3]
    bj = [c for c in act if c.endswith(".BJ") and c in have][:3]
    other = [c for c in act if c not in set(kc) | set(bj) and c in have][:10]
    gaps = kc + bj + other[:2]

    fx = build_fixture(gaps, n_other=10)
    c0, act0, miss0 = counts()
    if REC.exists():
        REC.unlink()
    install_recorder()
    res = run_backfill(child=True)
    got = recorded()
    c1, _, miss1 = counts()
    expect = [c.split(".")[0] for c in sorted(gaps, key=_gap_rank)]
    ok = got[: len(expect)] == expect and not miss1
    return {
        "样本": len(fx["all"]), "prev日": fx["prev"],
        "缺口(构造)": gaps, "补前今日行": c0, "补前缺口数": len(miss0),
        "补后今日行": c1, "补后缺口数": len(miss1),
        "前8次取数顺序": got[: len(expect)], "期望顺序": expect,
        "补回命中清单": [c for c in gaps if c not in set(miss1)],
        "结果读数": {k: res.get(k) for k in ("ok", "today_cnt", "gap_total", "gap_ok", "gap_resumed_from")},
        "断言_缺口优先": ok,
    }


# ── 实验 B：中断可续 ─────────────────────────────────────────────────────────
def phase_b() -> dict:
    from app.services.fetch_service import _gap_rank

    con = sqlite3.connect(f"file:{PROD_DB.as_posix()}?mode=ro", uri=True)
    have = {r[0] for r in con.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (TODAY,))}
    act = sorted(r[0] for r in con.execute("SELECT ts_code FROM stock_basic WHERE is_active=1"))
    con.close()
    kc = [c for c in act if c.split(".")[0].startswith(("688", "689")) and c in have][:3]
    bj = [c for c in act if c.endswith(".BJ") and c in have][:3]
    other = [c for c in act if c not in set(kc) | set(bj) and c in have][:20]
    gaps = kc + bj + other[:14]                       # 20 只
    # 样本要**足够大**让缺口占比 <50%：否则会命中「源未就绪」守门（>50% 交回全表扫），
    # 缺口阶段根本不启动 —— 那是**真按设计走**，但会让本实验测不到可续性。
    fx = build_fixture(gaps, n_other=45)
    c0, _, miss0 = counts()
    if REC.exists():
        REC.unlink()

    # 起子进程，等它真取到 7 只（跨过每 5 只一次的进度落盘）再**强杀**
    p = subprocess.Popen([sys.executable, __file__, "--child"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    deadline = time.time() + 240
    while time.time() < deadline and len(recorded()) < 7:
        time.sleep(0.5)
    killed_at = len(recorded())
    p.kill()
    p.wait(timeout=30)
    lock = ISO / "logs" / "kline_fetch.lock"
    mid = json.loads((ISO / "data" / "kline_backfill_state.json").read_text(encoding="utf-8")) \
        if (ISO / "data" / "kline_backfill_state.json").exists() else {}
    # 交叉验证「锁内 pid 是否真死」：tasklist 是独立进程，不受本进程持有的句柄影响
    lock_pid = lock.read_text(encoding="utf-8").strip() if lock.exists() else ""
    tl = subprocess.run(["tasklist", "/FI", f"PID eq {lock_pid}"], capture_output=True,
                        text=True, encoding="utf-8", errors="replace").stdout if lock_pid else ""
    pid_really_gone = f" {lock_pid} " not in tl
    # 隔离锁变量（本单明确不动锁语义）：脚手架与持锁进程同进程持句柄 ⇒ 探活假阳，
    # 会让重跑被「被占锁」分支提前 return。生产里探针来自**另一个进程**，无此问题。
    if pid_really_gone and lock.exists():
        lock.unlink()

    # 重跑（不杀）；先装记录器，才能看到「重跑第一只取的是谁」
    # 日志证据取法：跑完后**读全文、取最后一条**「补缺阶段：今日缺口」行（本轮重跑必然是最新一条）；
    # 不用「按偏移读增量」——中文日志里字节偏移 ≠ 字符下标，且多一个可错的中间量。
    install_recorder()
    res2 = run_backfill(child=True)
    lines = log_path().read_text(encoding="utf-8", errors="replace").splitlines()
    phase_lines = [ln for ln in lines if "补缺阶段：今日缺口" in ln]
    last_line = phase_lines[-1] if phase_lines else ""
    m = re.search(r"上次进度 (\d+)/", last_line)
    resumed_logged = int(m.group(1)) if m else -1
    c2, _, miss2 = counts()
    first_after = recorded()[killed_at: killed_at + 1]
    first_orig = sorted(gaps, key=_gap_rank)[0].split(".")[0]
    return {
        "缺口(构造)": len(gaps), "补前今日行": c0, "补前缺口数": len(miss0),
        "被杀时已取数": killed_at,
        "被杀后_锁残留": lock.exists() or f"已清（tasklist 判 pid {lock_pid} 已消失）",
        "被杀后_进度盘": {k: mid.get(k) for k in ("date", "total", "cursor")},
        "被杀后_pending数": len(mid.get("pending") or []),
        "重跑读数": {k: res2.get(k) for k in ("ok", "today_cnt", "gap_total", "gap_ok", "gap_resumed_from")},
        "重跑首只取数": first_after, "原队列首只": first_orig, "重跑后缺口数": len(miss2),
        "重跑日志_最后一条补缺阶段行": last_line,
        "调试_日志文件": {"路径": str(log_path()), "存在": log_path().exists(),
                        "行数": len(lines), "补缺阶段行数": len(phase_lines)},
        "断言_从剩余继续": (
            int(res2.get("gap_resumed_from") or 0) >= 5      # 读数：从第 5 只之后继续
            and resumed_logged == int(res2.get("gap_resumed_from") or 0)  # 日志口径与读数一致
            and "从剩余继续" in last_line                      # 日志明写「从剩余继续」而非「重算队列」
            and first_after != [first_orig]                   # 首只取数不是原队列首只（688001）
            and not miss2                                     # 最终缺口归零
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all", choices=["a", "b", "all"])
    ap.add_argument("--child", action="store_true", help="内部用：子进程只跑一次补拉并打印结果")
    a = ap.parse_args()
    if a.child:
        install_recorder()
        print("{RESULT}" + json.dumps(run_backfill(child=True), ensure_ascii=False))
        return 0

    out = {}
    if a.phase in ("a", "all"):
        out["实验A_缺口优先"] = phase_a()
    if a.phase in ("b", "all"):
        out["实验B_中断可续"] = phase_b()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    # 汇总写 ISO 之外（phase_b 会 rmtree 重建 ISO）
    (ROOT / "_tmp" / "claude-2255-summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0 if all(v.get("断言_缺口优先", v.get("断言_从剩余继续", False)) for v in out.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
