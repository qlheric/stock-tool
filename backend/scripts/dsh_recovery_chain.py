# -*- coding: utf-8 -*-
"""断网后恢复链（一次跑完）：K 线补缺 → 指标补算 → 进化回填闭环。

设计意图：2026-09-24 高铁断网夜，整条 20:00→20:35 链被压住。
本脚本把「按手册顺序补齐」做成一个自跑任务，**不依赖人盯**，每步都有读数与判据。

用法（后台跑）：
    cd backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\dsh_recovery_chain.py
"""
import datetime as dt
import os
import sqlite3
import subprocess
import sys
import time

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = dt.date.today().isoformat()
LOCK = r"G:\workagent1\stock-tool\logs\kline_fetch.lock"
PY = sys.executable
T0 = time.time()


def log(msg):
    print("[{}] {}".format(dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def conn():
    return sqlite3.connect(DB, uri=True)


def cnt(table, dcol):
    c = conn()
    try:
        return c.execute("SELECT count(*) FROM {} WHERE {}=?".format(table, dcol), (T,)).fetchone()[0]
    finally:
        c.close()


def missing():
    c = conn()
    try:
        have = {r[0] for r in c.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (T,))}
        act = [r[0] for r in c.execute("SELECT ts_code FROM stock_basic WHERE is_active=1")]
    finally:
        c.close()
    return [x for x in act if x not in have]


def lock_free():
    if not os.path.exists(LOCK):
        return True
    try:
        pid = int((open(LOCK, encoding="utf-8").read().strip() or 0))
    except Exception:  # noqa: BLE001
        return True
    try:
        os.kill(pid, 0)
        return False          # owner alive
    except OSError:
        return True           # owner dead


log("恢复链启动 · 目标 = K线 → 指标 → 进化")

# ---------- 步骤 1：等另一个补缺跑完（锁空闲）----------
log("步骤1：等待现有 K 线补拉释放锁（最多 45 分钟）…")
deadline = time.time() + 45 * 60
while time.time() < deadline:
    if lock_free():
        log("  锁已空闲")
        break
    time.sleep(30)
else:
    log("  ⚠ 45 分钟仍被占用 ⇒ 继续（定向补缺不走该锁，可并行）")

# ---------- 步骤 2：定向补缺（两轮，第二轮捞源超时的）----------
from app.services.fetch_service import update_daily_kline  # noqa: E402


def fill(round_no: int, targets: list):
    ok = fail = 0
    for i, code in enumerate(targets, 1):
        try:
            update_daily_kline(symbol=code.split(".")[0], incremental_days=5)
            ok += 1
        except Exception as e:  # noqa: BLE001
            fail += 1
            if fail <= 3:
                log("  ! {} {}".format(code, str(e)[:70]))
        if i % 100 == 0:
            log("  轮{} [{}/{}] 今日K线={} 缺 {}".format(round_no, i, len(targets), cnt("kline_daily", "trade_date"), len(missing())))
    log("  轮{} 完成：成功 {} 异常 {}  今日K线={} 缺 {}".format(round_no, ok, fail, cnt("kline_daily", "trade_date"), len(missing())))


for rnd in (1, 2):
    miss = missing()
    log("步骤2.{}：定向补缺，待补 {} 只".format(rnd, len(miss)))
    if not miss:
        log("  已无缺口 ⇒ 跳过")
        break
    # 优先补 688/920（结构上最容易被全表扫描漏掉的）
    miss.sort(key=lambda c: (0 if c.split(".")[0].startswith(("688", "689")) else (1 if c.endswith(".BJ") else 2), c))
    fill(rnd, miss)
    if rnd == 1:
        time.sleep(5)

log("步骤2 结束：今日K线 = {}（活跃 5568）".format(cnt("kline_daily", "trade_date")))

# ---------- 步骤 3：指标补算 ----------
log("步骤3：指标补算（fetch_indicators，约 30 分钟）…")
try:
    r = subprocess.run([PY, "-X", "utf8", "-m", "scripts.fetch_indicators"],
                       cwd=BACKEND, capture_output=True, text=True, timeout=3600)
    tail = (r.stdout or "").strip().splitlines()[-6:]
    log("  returncode={}".format(r.returncode))
    for l in tail:
        log("    " + l[:140])
except Exception as e:  # noqa: BLE001
    log("  指标补算异常: {}".format(str(e)[:150]))
log("  今日指标 = {}".format(cnt("indicator_daily", "trade_date")))

# ---------- 步骤 4：进化（**调生产 job，自带数据完整度守门**）----------
log("步骤4：进化（调生产 job_strategy_evolution，自动遵守完整度守门）…")

# 先报 K 线完整度（守门门槛 = max(3000, 基准*95%) = 4952）
try:
    from app.services.fetch_service import kline_completeness
    comp = kline_completeness(T)
    log("  kline_completeness: count={} base={} need={}".format(
        comp.get("count"), comp.get("base"), comp.get("need")))
    if comp.get("need"):
        log("  ⚠ 仍低于门槛 ⇒ 生产 job 只会回填历史、不做决策（宁缺毋滥，属正确行为）")
except Exception as e:  # noqa: BLE001
    log("  kline_completeness 读取失败: {}".format(str(e)[:120]))

# 4a 历史回填（无害有益，任何情况下都该做）
try:
    from app.services.evolution_service import backfill_evolution
    log("  backfill_evolution() -> {}".format(str(backfill_evolution())[:150]))
except Exception as e:  # noqa: BLE001
    log("  backfill_evolution 异常: {}".format(str(e)[:150]))

# 4b 生产进化 job（含 evo_pause + 完整度守门）
try:
    from app.collectors.jobs import job_strategy_evolution
    log("  调用 job_strategy_evolution() …")
    job_strategy_evolution()
    log("  job_strategy_evolution() 返回")
except Exception as e:  # noqa: BLE001
    log("  job_strategy_evolution 异常: {}".format(str(e)[:200]))

log("步骤4 结束：今日进化 = {}  轮次 = {}".format(
    cnt("strategy_evolution", "trade_date"), cnt("evolution_round", "trade_date")))

log("=" * 60)
log("恢复链完成，用时 {:.1f} 分钟".format((time.time() - T0) / 60))
log("最终：K线={} 指标={} 进化={} 轮次={}".format(
    cnt("kline_daily", "trade_date"), cnt("indicator_daily", "trade_date"),
    cnt("strategy_evolution", "trade_date"), cnt("evolution_round", "trade_date")))
log("=" * 60)
