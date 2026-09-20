"""数据采集服务：供脚本（scripts/*）与定时任务（collectors/jobs.py）共用的编排逻辑。

职责：
- update_daily_kline:    全量/增量拉取日K线
- update_minute_kline:   拉取自选股池分钟线
- fix_kline_gaps:        按交易日历补缺日K线
"""
import datetime as dt
import os
import time
from pathlib import Path

from sqlalchemy import func, select

from app.collectors.akshare_adapter import AkshareAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.services.ingest import upsert_kline_daily, upsert_kline_minute
from app.utils.trade_calendar import get_trade_calendar

logger = get_logger("fetch_service", "data")

DEFAULT_YEARS = 3

# K 线补拉互斥锁文件：跨进程/多线程防止并发补拉（90 分钟全量遍历重复拉取 + SQLite 竞争）
_FETCH_LOCK = Path(r"G:\workagent1\stock-tool\logs\kline_fetch.lock")
# TTL 4 小时：补拉全市场约 90 分钟+（5000只×0.8s限流），TTL 必须显著大于任务时长，
# 否则运行 1 小时后锁被误判过期、并发启动第二个补拉（曾致页面卡死）
_FETCH_TTL = 4 * 3600


def _fetch_lock_path() -> Path:
    """锁文件路径（logs 目录；目录不存在时创建，避免 os.open FileNotFoundError）。"""
    from app.core.config import LOG_DIR

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return LOG_DIR / "kline_fetch.lock"


def _pid_alive(pid: int) -> bool:
    """跨平台判断 pid 是否存活（只探活，绝不向目标进程发任何信号）。

    Windows 上 os.kill(pid, 0) 的真实语义是 GenerateConsoleCtrlEvent(CTRL_C_EVENT, pid)
    （signal.CTRL_C_EVENT == 0），即给该 pid 对应的控制台进程组发 Ctrl+C——若锁内 pid
    命中本服务控制台进程组，等同给自己发 Ctrl+C（自杀路径）。故 Windows 改用
    kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION=0x1000) 只查句柄、不发信号：
    返回有效句柄=存活（用完 CloseHandle 释放），返回 0=不存在/不可查询，判死亡。
    非 Windows 用 os.kill(pid, 0) 标准探活，进程不存在抛 ProcessLookupError（OSError 子类）。
    """
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _lock_owner_dead(lock: Path) -> bool:
    """锁内 pid 进程是否已死（强杀后 finally 未执行、锁残留 4h 的根因）。

    探活走 _pid_alive（跨平台安全，Windows 上不发信号）。
    读不出 pid（空锁/损坏）或 pid<=0 视为死锁，可清理。
    ponytail: 探活有 pid 复用窗口——强杀后 pid 可能被系统复用给新进程导致误判存活，
    极端情况下由 _FETCH_TTL(4h) 过期分支兜底清理。
    """
    try:
        pid = int(lock.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return True
    if pid <= 0:
        return True
    return not _pid_alive(pid)


def kline_completeness(today: str) -> dict:
    """今日 K 线完整度：条数 + 基准（最近历史交易日条数）+ 是否需补拉。

    基准 = 今天之前最近一个非空交易日的条数（≈ 全市场正常数）。
    需补拉：今日 < max(3000, 基准*0.95)。避免固定阈值 3000 导致
    "已有 3500 条但缺 2000 只"不补拉的漏洞。

    北交所（ts_code 后缀 .BJ）新浪/腾讯/东财三源均不支持日 K，属永久缺口：
    若计入会把基准抬到含 341 只北交所的虚高值，使沪深完整日也被误判"数据缺"
    而每晚暂停进化。故今日条数与基准统计均排除 .BJ，判据只在沪深市场内比较。
    """
    # 北交所日 K 永久缺口，统计完整度时排除（ts_code 后缀 .BJ）
    not_bj = ~KlineDaily.ts_code.like("%.BJ")
    db = SessionLocal()
    try:
        cnt = db.execute(
            select(func.count(KlineDaily.id))
            .where(KlineDaily.trade_date == today, not_bj)
        ).scalar() or 0
        prev = db.execute(
            select(KlineDaily.trade_date)
            .where(KlineDaily.trade_date < today, not_bj)
            .order_by(KlineDaily.trade_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        base = 0
        if prev:
            base = db.execute(
                select(func.count(KlineDaily.id))
                .where(KlineDaily.trade_date == prev, not_bj)
            ).scalar() or 0
        need = cnt < max(3000, int(base * 0.95))
        return {"today": today, "count": cnt, "base": base, "need": need}
    finally:
        db.close()


def fetch_daily_kline_safe(incremental_days: int = 5, require_today: bool = False) -> dict:
    """补拉全市场日 K（文件锁互斥：同一时间只有一个补拉在跑）。

    心跳(5min)/启动自愈/20:00 数据就绪都可能触发补拉，无互斥时会并发启动
    多个 90 分钟的全量遍历 → 重复网络请求 + SQLite 锁竞争（曾致页面卡死）。

    P0（2026-09-18 单 `20260918-1204`）：
    - `require_today=True` = 调用方**已知今日 K 线缺失**（心跳/启动自愈/20:00 兜底/posttrade
      都是在 `kline_completeness.need` 为真时才走到这里）。首轮若「一只都没拿到当日」，
      说明**启动时刻早于数据源就绪**（09-17 实况：15:30 首轮跑 74 分钟、逐只 +0 条，
      靠 18:48 第二轮才写入当日 2847 行）⇒ 释放锁后**有界重试 1 轮**，不再白等下一次心跳。
    - 锁被占时**不得静默**：原来只打 INFO「本次跳过」，导致 15:35 官方 posttrade
      20 毫秒「成功」收场、此后 33 次心跳续跳全部无声（今日 K 线靠运气才落库）。
    """
    lock = _fetch_lock_path()
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            # pid 探活优先：强杀进程后锁残留，pid 已死即可清理，无需等 TTL(4h) 过期
            if _lock_owner_dead(lock):
                logger.warning("K线补拉锁残留（锁内 pid 进程已死），清理后重试")
                lock.unlink(missing_ok=True)
                return fetch_daily_kline_safe(incremental_days, require_today)
            # TTL 兜底：进程存活但卡死超过 TTL（长任务误判风险低，保留原语义）
            if time.time() - lock.stat().st_mtime > _FETCH_TTL:
                lock.unlink(missing_ok=True)
                return fetch_daily_kline_safe(incremental_days, require_today)
        except OSError:
            pass
        # 被占锁 ⇒ ERROR（非 INFO）：写明「被谁占锁、占多久」，供 posttrade 收尾与复盘定位
        holder, held_s = "读取失败", -1.0
        try:
            holder = lock.read_text(encoding="utf-8").strip() or "(空锁，无 pid)"
            held_s = time.time() - lock.stat().st_mtime
        except (OSError, ValueError):
            pass
        logger.error(
            "K线补拉锁被占用，本次跳过（require_today=%s）：锁=%s 持有者 pid=%s 已持有 %.0f 秒（约 %.1f 分钟）",
            require_today, lock, holder, held_s, held_s / 60.0,
        )
        return {
            "ok": 0, "fail": 0, "rows": 0, "skipped": True,
            "lock_holder": holder, "lock_held_s": round(held_s, 1), "today_cnt": 0,
        }
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        res = update_daily_kline(incremental_days=incremental_days)
    finally:
        # 先释放锁再考虑重试，否则重试会被自己的锁挡住
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass
    # 首轮一只都没拿到当日 ⇒ 启动早于数据源就绪，有界重试 1 轮（require_today 转 False 防递归）
    if require_today and res.get("ok") and not res.get("today_cnt"):
        logger.error(
            "K线补拉首轮未覆盖当日（成功 %s 只 / 当日 %s 只）⇒ 触发有界重试 1 轮",
            res.get("ok"), res.get("today_cnt", 0),
        )
        retry = fetch_daily_kline_safe(incremental_days, require_today=False)
        return {**retry, "retried": True, "first_round_today_cnt": 0}
    return res


def get_active_stocks(limit: int = 0, symbol: str = "") -> list[StockBasic]:
    """获取要处理的股票列表。symbol 优先，其次 limit 截断，否则全量。"""
    db = SessionLocal()
    try:
        if symbol:
            return db.query(StockBasic).filter(StockBasic.symbol == symbol).all()
        query = db.query(StockBasic).filter(StockBasic.is_active == 1)
        return query.limit(limit).all() if limit else query.all()
    finally:
        db.close()


def update_daily_kline(
    start: str = "",
    limit: int = 0,
    symbol: str = "",
    incremental_days: int = 0,
) -> dict:
    """拉取日K线。

    incremental_days > 0 时：只拉最近 N 个自然日的增量（调度器盘后使用，避免全量重拉）。
    """
    if incremental_days > 0:
        start = (dt.date.today() - dt.timedelta(days=incremental_days)).strftime("%Y-%m-%d")
    if not start:
        start = (dt.date.today() - dt.timedelta(days=365 * DEFAULT_YEARS)).strftime("%Y-%m-%d")

    stocks = get_active_stocks(limit=limit, symbol=symbol)
    if not stocks:
        logger.error("无股票记录，请先运行 scripts/fetch_stock_basic")
        return {"ok": 0, "fail": 0, "rows": 0}

    adapter = AkshareAdapter()
    db = SessionLocal()
    ok = fail = rows = 0
    # P0 新增：当日覆盖只数。仅看 rows>0 会把「跑完 74 分钟、全是 09-14~09-16 的旧数据」
    # 判成成功（09-17 实况：逐只 +0 条 / 当日 0 只，却无任何告警）⇒ 必须单独量「当日」。
    today = dt.date.today().strftime("%Y-%m-%d")
    today_cnt = 0
    # 盘后（≥15:30）传 expect_today=True：收盘后当日 K 线应到未到时由腾讯补尾日；
    # 盘中保持 False，避免半根 K 入账（宁缺毋滥）。对齐 job_posttrade 15:35 / 心跳 15:30 / 20:00 兜底语义。
    expect_today = dt.datetime.now().time() >= dt.time(15, 30)
    try:
        for stock in stocks:
            try:
                records = adapter.get_kline_daily(stock.symbol, start, expect_today=expect_today)
                if records:
                    n = upsert_kline_daily(db, stock.ts_code, records)
                    rows += n
                    if records[-1]["trade_date"] == today:
                        today_cnt += 1
                    logger.info(
                        "OK %s %s +%d 条（%s~%s）", stock.symbol, stock.name, n,
                        records[0]["trade_date"], records[-1]["trade_date"],
                    )
                else:
                    logger.info("EMPTY %s %s", stock.symbol, stock.name)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("FAIL %s %s: %s", stock.symbol, stock.name, exc)
        logger.info("日K拉取完成：成功 %d，失败 %d，写入 %d 行，含当日 %d 只", ok, fail, rows, today_cnt)
        # 结束断言（P0 要求③）：盘后本应拿到当日，若一只都没有 ⇒ ERROR（否则整轮"成功"是假象）
        if expect_today and ok and today_cnt == 0:
            logger.error(
                "日K拉取结束但当日(%s)零覆盖：成功 %d 只全部无当日数据"
                "（数据源未就绪 或 区间上界未含当日）⇒ 今日 K 线仍缺，需重试",
                today, ok,
            )
    finally:
        db.close()
    return {"ok": ok, "fail": fail, "rows": rows, "today": today, "today_cnt": today_cnt}


def update_minute_kline(freq: str = "5", limit: int = 0, symbol: str = "") -> dict:
    """拉取分钟线（新浪仅返回最近约 8 个交易日滚动窗口）。

    limit=0 表示全市场；建议调度器传入自选/候选池数量。
    """
    stocks = get_active_stocks(limit=limit, symbol=symbol)
    if not stocks:
        return {"ok": 0, "fail": 0, "rows": 0}

    adapter = AkshareAdapter()
    db = SessionLocal()
    ok = fail = rows = 0
    try:
        for stock in stocks:
            try:
                records = adapter.get_kline_minute(stock.symbol, freq=freq)
                if records:
                    n = upsert_kline_minute(db, stock.ts_code, freq, records)
                    rows += n
                ok += 1
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("FAIL %s 分钟线: %s", stock.symbol, exc)
        logger.info("分钟线拉取完成(freq=%s)：成功 %d，失败 %d，写入 %d 行", freq, ok, fail, rows)
    finally:
        db.close()
    return {"ok": ok, "fail": fail, "rows": rows}


def fix_kline_gaps(limit: int = 0, symbol: str = "") -> dict:
    """按交易日历查找日K线缺口并补拉（幂等，只补缺失交易日）。

    注意：停牌股票的"缺口"会被误报，补拉后仍缺属正常，记录在 fixed 之外。
    """
    calendar = get_trade_calendar()
    stocks = get_active_stocks(limit=limit, symbol=symbol)
    db = SessionLocal()
    checked = fixed = still_missing = 0
    try:
        for stock in stocks:
            dates = {
                r[0]
                for r in db.query(KlineDaily.trade_date)
                .filter(KlineDaily.ts_code == stock.ts_code)
                .all()
            }
            if not dates:
                continue
            checked += 1
            lo, hi = min(dates), max(dates)
            missing = sorted(d for d in calendar if lo <= d <= hi and d not in dates)
            if not missing:
                continue

            # 补拉整个区间（幂等 upsert 会自动跳过已有交易日）
            records = AkshareAdapter().get_kline_daily(stock.symbol, lo, hi)
            if records:
                upsert_kline_daily(db, stock.ts_code, records)
                fixed += 1
                logger.info("补缺 OK %s %s（缺 %d 个交易日）", stock.symbol, stock.name, len(missing))
            else:
                still_missing += 1
                logger.warning("补缺无数据 %s %s（可能停牌）", stock.symbol, stock.name)
        logger.info("补缺完成：检查 %d 只，修复 %d 只，仍缺 %d 只", checked, fixed, still_missing)
    finally:
        db.close()
    return {"checked": checked, "fixed": fixed, "still_missing": still_missing}
