# -*- coding: utf-8 -*-
r"""E2 影子库**日增量**（T-5 口径）—— 常驻运维脚本（AGENTS.md `v1.8.12` 例外：可落生产树 `scripts/`）

为什么要有它（2026-09-19 实测结论）：
    影子库原先按「自然周开批」写（a1/a2/a3/a4/a5），但 `replay_shadow_write.py` 的行级过滤是
    `hist_days>=60 & fwd5.notna()` —— **fwd5 需要未来 5 个交易日** ⇒ 可用截面前沿**每天只前进 1 天**，
    「逐周开批」在前沿必然要么少写一天、要么写成伪历史。⇒ 改为**每日补 1 个到期截面**。
    实测锚点：2026-09-18 面板刷新后，`09-11` 到期（fwd5 = 09-14..09-18 齐），`09-14` 尚缺 `09-21`。

2026-09-20（派单 20260920-1209）**成组切换到时点宇宙**：
    面板源 / 批次名 / 宇宙判据三处**全部改从写入器 import**；新批次名带宇宙前缀（`pitd<YYYYMMDD>`），
    旧批次 a1–a5 不带标记、来源=现行宇宙，**不回溯改名**。本文件不再持有任何独立的面板常量。

行为（幂等、可反复跑）：
    1) 读影子表 `MAX(trade_date)`（**全表前沿**）+ **本宇宙前沿** `MAX(... WHERE replay_batch LIKE '<宇宙>%')`；
       若全表前沿来自**别的宇宙**的批次 ⇒ 落一行 `⚠ 警告`（两宇宙在表内交错）后**仍按全表前沿推进**，
       理由是漏截面比"批次名与前沿来源不一致"更贵；而新行一律写进**带本宇宙前缀**的批次，故宇宙归属不丢。
    2) 载入面板 pkl（**= 写入器同一个源**，2026-09-20 起 = 时点 PIT），按**与写入器同一条行级过滤**
       （`hist_days>=60 & fwd5.notna()`）求「**> MAX 的最早可用截面**」；
    3) 没有 ⇒ 落一行「无新到期截面」日志并 **exit 0**（no-op 是正常态）；影子库为空 ⇒ 同样 no-op（拒从 2019 补）；
    4) 有 ⇒ 调 `scripts/replay_shadow_write.py commit --from D --to D --batch <宇宙>d<D> --confirm`
       （`REPLAY_SHADOW_WRITE=prod`），随后**读回复核**（批次行数/截面数）。
    5) **先落盘、后打印**（v1.8.19②）；stdout 强制 UTF-8（防 GBK 崩）。

用法：backend\.venv\Scripts\python.exe -X utf8 scripts\dsh_replay_daily_increment.py [--dry]
"""
import io
import os
import sqlite3
import subprocess
import sys
import time

ROOT = r"G:\workagent1\stock-tool"
DB = os.path.join(ROOT, "data", "stock_tool.db")
WRITER = os.path.join(ROOT, "scripts", "replay_shadow_write.py")
LOG = os.path.join(ROOT, "logs", "replay_daily_increment.log")

# 面板源 / 批次名生成器 / 宇宙判据 **一律从写入器取**（唯一真源）。
# 2026-09-20 前本文件自持一份 `PANEL` 常量，与写入器各写各的路径 —— 派单 20260920-1209 §二.1
# 要的正是「三件同源」，故这里不再保留任何独立的面板常量。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from replay_shadow_write import (PANEL_PKL_WRITE, UNIVERSE_LABEL,  # noqa: E402
                                 batch_universe, make_batch_name, panel_universe)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

BUF = []


def say(msg: str) -> None:
    BUF.append("%s | %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))


def flush_log() -> None:
    """先落盘、后打印（v1.8.19②）。"""
    txt = "\n".join(BUF) + "\n"
    try:
        with io.open(LOG, "a", encoding="utf-8") as f:
            f.write(txt)
    except Exception as exc:  # noqa: BLE001
        print("写日志失败: %r" % (exc,), file=sys.stderr)
    print(txt, end="")


def _db_arg() -> str:
    """`--db <副本>` 覆盖目标库（默认生产）。**只用于自测/阳性对照** —— 生产调用不带此参数。
    有了它，派单 §三.3 的两条对照才能在副本上跑**真脚本**（跑逻辑的副本，不是逻辑的副本）。"""
    for i, a in enumerate(sys.argv):
        if a == "--db" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--db="):
            return a.split("=", 1)[1]
    return DB


def main() -> int:
    dry = "--dry" in sys.argv
    db = _db_arg()
    uni = panel_universe(PANEL_PKL_WRITE)
    say("目标库 = %s%s" % (db, "" if db == DB else "（**副本**，非生产）"))
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    con.execute("PRAGMA query_only=1")
    mx = con.execute("SELECT MAX(trade_date) FROM strategy_evolution_replay").fetchone()[0]
    mx_u = con.execute("SELECT MAX(trade_date) FROM strategy_evolution_replay "
                       "WHERE replay_batch LIKE ?", (uni + "%",)).fetchone()[0]
    at_max = [r[0] for r in con.execute(
        "SELECT DISTINCT replay_batch FROM strategy_evolution_replay WHERE trade_date=?", (mx,))] if mx else []
    con.close()
    say("影子库 MAX(trade_date)：本宇宙(%s)=%s / 全表=%s；该截面所属批次=%s"
        % (uni, mx_u, mx, at_max or "无"))
    if mx is None:
        # 空表（或从没写过任何批次）时**拒跑**：此时「> MAX」退化成"所有截面"，会从 2019 年最早截面开始补，
        # 那是错的（该由月末/区间批次先铺底）。宁可 no-op 也不写脏。
        say("no-op：影子库为空，无前沿可推 —— 先跑月末/区间批次铺底，exit 0")
        flush_log()
        return 0
    if uni not in {batch_universe(b) for b in at_max}:
        # 派单 20260920-1209 §三.3 阳性对照②的**选定行为 = 报出警告**（不红、不静默）：
        # 全表 MAX 落在别的宇宙的批次上 ⇒ 说明两宇宙的行在同一张表里交错。本脚本仍按**全表前沿**
        # 推进（否则会漏截面），但每行都写进**带本宇宙前缀的批次**里，且此处留下可 grep 的告警。
        say("⚠ 警告：全表前沿 %s 来自非本宇宙批次 %s —— 两宇宙在表内交错；"
            "本次仍按全表前沿推进，新行一律落 %s 宇宙批次" % (mx, at_max, uni))

    import pandas as pd  # 局部 import：只有走到这一步才付载入代价
    p = pd.read_pickle(PANEL_PKL_WRITE)
    ok = p["hist_days"] >= 60
    sel = p[ok & p["fwd5"].notna()]
    dates = sorted(d for d in sel["trade_date"].astype(str).unique() if d > str(mx))
    say("面板 %s（%s）可用截面（> MAX）= %s"
        % (os.path.basename(PANEL_PKL_WRITE), UNIVERSE_LABEL[uni], dates[:5] or "无"))
    if not dates:
        say("no-op：无新到期截面（前向 5 日未齐）—— 正常态，exit 0")
        flush_log()
        return 0

    d = dates[0]
    batch = make_batch_name(PANEL_PKL_WRITE, "daily", d)   # ex. pitd20260914
    if dry:
        say("DRY：将写批次 %s（%s ~ %s），未执行" % (batch, d, d))
        flush_log()
        return 0

    env = dict(os.environ, REPLAY_SHADOW_WRITE="prod", PYTHONIOENCODING="utf-8")
    cmd = [sys.executable, WRITER, "commit", "--from", d, "--to", d, "--batch", batch, "--confirm"]
    if db != DB:
        cmd += ["--db", db]          # 自测：把写入也导向同一份副本（生产路径不带）
    say("执行：%s" % " ".join(cmd[1:]))
    r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (r.stdout or "").strip().splitlines()[-3:]
    for ln in tail:
        say("写入器输出：%s" % ln)
    say("写入器退出码 = %d" % r.returncode)
    if r.returncode != 0:
        say("FAILED（stderr 尾部）：%s" % (r.stderr or "")[-300:])

    # 读回复核
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    con.execute("PRAGMA query_only=1")
    n, x = con.execute("SELECT COUNT(*), COUNT(DISTINCT trade_date) FROM strategy_evolution_replay "
                       "WHERE replay_batch=?", (batch,)).fetchone()
    tot = con.execute("SELECT COUNT(*) FROM strategy_evolution_replay").fetchone()[0]
    dmax = con.execute("SELECT MAX(trade_date) FROM strategy_evolution_replay").fetchone()[0]
    con.close()
    say("复核：批次 %s = %d 行 / %d 截面；全表 %d 行；MAX(trade_date) = %s" % (batch, n, x, tot, dmax))
    ok2 = (n > 0 and x == 1)
    say("判据：批次非空且单截面 = %s" % ok2)
    flush_log()
    return 0 if (r.returncode == 0 and ok2) else 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:  # noqa: BLE001
        say("EXCEPTION: %r" % (exc,))
        flush_log()
        code = 2
    sys.exit(code)
