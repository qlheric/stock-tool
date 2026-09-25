# -*- coding: utf-8 -*-
"""全 A 财务因子扩池 · 无代理包装（2026-09-11 DSH 立）

**为什么需要这个包装**（py-spy 实证，不是猜）：
  全 A 扩池任务两次"跑起来就再也不动"——`py-spy dump` 抓到线程栈停在
  `income() → _prepare_proxy → ssl_wrap_socket → do_handshake`，即**请求走 Clash 代理
  （127.0.0.1:7897），TLS 握手无限挂起**；同一时刻直连（无代理）实测 200 / 0.23s。
  时间线吻合：扩池 01:17:52 起跑，而代理是 ~01:1x 改的。

对策（三件，都在本包装内，不动生产 service 代码）：
  1. **清空代理环境变量** + `NO_PROXY=api.tushare.pro`（境内接口本不该走代理）；
  2. `socket.setdefaulttimeout(20)` 兜底：任何漏网请求也不会无限挂起；
  3. **心跳线程**：每 60 秒把"已落库行数"写进 `logs/factor_full_run.log`，
     避免长任务再次"静默死亡"（服务侧进度日志 500 只才打一行，太粗）。

用法（backend/ 目录下）：python -m scripts.fetch_financial_factors_noproxy
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

# ── 1) 先清代理，再 import 任何网络库 ──
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "api.tushare.pro,localhost,127.0.0.1"
os.environ["no_proxy"] = os.environ["NO_PROXY"]
# ── 2) 全局 socket 超时兜底 ──
socket.setdefaulttimeout(20)

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.stdout.reconfigure(encoding="utf-8")

from app.core.database import SessionLocal  # noqa: E402
from app.models.financial_factor import FinancialFactor  # noqa: E402
from app.services.financial_factor_service import fetch_financial_factors  # noqa: E402

LOGFILE = Path(r"G:\workagent1\stock-tool\logs\factor_full_run.log")


def _log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    try:
        LOGFILE.parent.mkdir(parents=True, exist_ok=True)
        with LOGFILE.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    print(line, end="", flush=True)


def _count() -> int:
    db = SessionLocal()
    try:
        return db.query(FinancialFactor).count()
    finally:
        db.close()


# ── 3b) 进度计数：包一层 adapter.fina_indicator（每股 1 次）──
# 为什么不用"落库行数"当进度：`upsert_financial_factor` 是**幂等 upsert**，
# 已存在的股票只做 UPDATE → **行数/码数都不变**。2026-09-11 DSH 就是被这个指标骗了，
# 误判"任务挂死"（其实在正常跑）。**幂等任务的进度必须数"处理过的股票数"，不能数落库行数。**
PROGRESS = {"done": 0}


def _instrument_adapter() -> None:
    from app.collectors.tushare_adapter import TushareAdapter

    orig = TushareAdapter.fina_indicator

    def counted(self, *args, **kwargs):
        out = orig(self, *args, **kwargs)
        PROGRESS["done"] += 1
        return out

    TushareAdapter.fina_indicator = counted


def _heartbeat(stop: threading.Event, t0: float, pool: int) -> None:
    last_rows, last_n = _count(), PROGRESS["done"]
    while not stop.wait(60):
        rows, n = _count(), PROGRESS["done"]
        elapsed = int(time.time() - t0) or 1
        rate = n / elapsed * 60          # 只/分
        tail = ""
        if rate > 0 and n < pool:
            tail = f"· 预计还需 {int((pool - n) / rate)} 分"
        _log(
            f"[全A扩池心跳] 已处理 {n}/{pool} 只（+{n - last_n}/分，{rate:.1f} 只/分）"
            f"· 落库 {rows} 行（+{rows - last_rows}）· 已运行 {elapsed}s{tail}"
        )
        last_rows, last_n = rows, n


def main() -> int:
    _instrument_adapter()
    from app.services.financial_factor_service import _sample_pool

    db = SessionLocal()
    try:
        pool = len(_sample_pool(db, None))
    finally:
        db.close()
    _log(f"=== 全A扩池启动（无代理）: 样本池 {pool} 只 · 起始 {_count()} 行 · "
         f"NO_PROXY={os.environ['NO_PROXY']} ===")
    t0 = time.time()
    stop = threading.Event()
    hb = threading.Thread(target=_heartbeat, args=(stop, t0, pool), daemon=True)
    hb.start()
    try:
        result = fetch_financial_factors(limit=None, start="20230101")
        _log(f"=== 全A扩池完成: {result} · 总耗时 {int(time.time() - t0)}s · "
             f"最终 {_count()} 行 ===")
        return 0
    except Exception as exc:  # noqa: BLE001
        _log(f"=== 全A扩池异常终止: {type(exc).__name__}: {exc} · 已运行 {int(time.time() - t0)}s ===")
        return 1
    finally:
        stop.set()


if __name__ == "__main__":
    raise SystemExit(main())
