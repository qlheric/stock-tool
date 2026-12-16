"""数据采集服务：供脚本（scripts/*）与定时任务（collectors/jobs.py）共用的编排逻辑。

职责：
- update_daily_kline:    全量/增量拉取日K线
- update_minute_kline:   拉取自选股池分钟线
- fix_kline_gaps:        按交易日历补缺日K线
"""
import datetime as dt
import json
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

# A1（2026-10-03）：日K「取数返空」占比告警阈值。
# 取值理由（不是拍脑袋）：结构性返空基线 = 北交所（新浪/腾讯/东财三源均不支持日K，
# 见 _GAP_MAX_ATTEMPTS 注释），约占活跃股 6%；20% 既不会被基线误触发，
# 又能抓住「源未就绪／接口变脸」这类整片返空（09-30 事故形态是近乎全返空 ⇒ 必触发）。
_EMPTY_ALERT_RATIO = 0.2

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
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            # 2026-12-16 修：OpenProcess 成功 ≠ 进程活着 —— 已退出但内核对象仍被别的进程持有
            #（如 watchdog 的 Popen 句柄未释放）时句柄照样能打开（实测：Popen 持有已退出子进程的句柄）。
            # 必须再查 GetExitCodeProcess：退出码 STILL_ACTIVE(259) 才算存活。
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True  # 查询失败：保守按存活处理（不误删别人的锁）
        finally:
            kernel32.CloseHandle(handle)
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


# ── 当日缺口优先 + 中断可续（P1 单 `20260924-2255-dsh-claude-kline-backfill-order-fix`）──
# 病根：`update_daily_kline` 按 `stock_basic` 顺序**从头全表扫**，而缺口全落在代码序末尾
# （688/920 结构性缺席）。一轮跑不完 ⇒ 下次仍从 `000001` 重来 ⇒ **尾部缺口永远补不上**
# （2026-09-24 断网夜实测：补拉 3 小时 `4352 → 4352` 零增长，缺口 618 只科创 + 346 只北交 = 100%）。
# 修法（本单 §三）：①当日缺口**先**补、688/920 优先；②队列/游标/剩余**落盘**，
# 重跑**只跑剩余缺口**（不从头再来）；③缺口补完再跑全表增量（历史修复）。
# 注意：本模块只改「补什么、按什么顺序补」，**锁语义不变**（互斥仍归 `fetch_daily_kline_safe`）。

# 同一交易日内单只最多尝试次数：北交所（`.BJ`）日 K 属已知永久缺口（新浪/腾讯/东财三源均不支持），
# 不设上限会让每轮心跳都白扫 346 只（每轮约 10 分钟）⇒ 记满即跳过；**跨日自动重置**（状态按 date 归零）。
_GAP_MAX_ATTEMPTS = 3


def _backfill_state_path() -> Path:
    """补拉进度台账路径（data 目录；目录不存在时创建）。"""
    from app.core.config import DATA_DIR

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / "kline_backfill_state.json"


def _load_backfill_state(path: Path) -> dict:
    """读进度台账；损坏/不存在一律返回空 dict（当作「当天还没跑过」）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_backfill_state(path: Path, state: dict) -> None:
    """原子写（tmp + os.replace）：被杀时不会留下半截 JSON。"""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:  # 落盘失败不阻断补拉本身
        logger.error("补拉进度落盘失败（不影响本轮补拉）：%s", exc)


def _gap_rank(ts_code: str) -> tuple[int, str]:
    """缺口优先级：科创板(688/689) → 北交所(.BJ) → 其余，同档按代码序（稳定可复现）。"""
    prefix = ts_code.split(".")[0]
    if prefix.startswith(("688", "689")):
        return (0, ts_code)
    if ts_code.endswith(".BJ"):
        return (1, ts_code)
    return (2, ts_code)


def today_missing_codes(db) -> list[str]:
    """今日无 K 线的活跃 ts_code，按 `_gap_rank` 排序（688/920 排最前）。

    **以库为真相**：本函数每次现算，「已补」的票自然不再出现 ⇒ 重跑天然只跑剩余缺口。
    """
    today = dt.date.today().strftime("%Y-%m-%d")
    have = {
        r[0] for r in db.query(KlineDaily.ts_code).filter(KlineDaily.trade_date == today).all()
    }
    act = [r[0] for r in db.query(StockBasic.ts_code).filter(StockBasic.is_active == 1).all()]
    return sorted((c for c in act if c not in have), key=_gap_rank)


def backfill_today_gaps(db, adapter, start: str, expect_today: bool) -> dict:
    """阶段一：**只补当日缺口**（688/920 优先），进度落盘、中断可续。

    与全表扫描的区别：全表扫描第 5000 只才轮到 688，中途一断就前功尽弃；
    本函数第一只就是 688，且每 20 只落一次盘 ⇒ 「跑到哪、还剩哪些」有据可查。
    """
    today = dt.date.today().strftime("%Y-%m-%d")
    state_path = _backfill_state_path()
    state = _load_backfill_state(state_path)
    same_day = state.get("date") == today
    attempts = dict(state.get("attempts") or {}) if same_day else {}
    prev_cursor = int(state.get("cursor") or 0) if same_day else 0
    prev_total = int(state.get("total") or 0) if same_day else 0

    missing = today_missing_codes(db)
    # 守门（防回归）：缺口占活跃股 >50% 是「**数据源还没出当日数据**」的形态（如 15:35 首轮），
    # 不是「尾部结构性缺口」。此时补缺阶段等于白扫一遍全市场，还会把 20:00 兜底的耗时翻倍
    # ⇒ 交回原有全表扫描逻辑，行为与改前逐字一致（09-17「15:30 首轮跑 74 分钟、逐只 +0 条」即此形态）。
    active_cnt = (
        db.query(func.count(StockBasic.ts_code)).filter(StockBasic.is_active == 1).scalar() or 0
    )
    if active_cnt and len(missing) > active_cnt * 0.5:
        logger.warning(
            "补缺阶段跳过：今日缺口 %d/%d 属「源未就绪」形态（>50%%）⇒ 交回全表扫描（本轮不判优先级）",
            len(missing), active_cnt,
        )
        return {"total": len(missing), "ok": 0, "fail": 0, "today_cnt": 0, "skipped": 0,
                "resumed_from": prev_cursor, "done": set(), "source_not_ready": True}

    skipped = [c for c in missing if attempts.get(c, 0) >= _GAP_MAX_ATTEMPTS]
    skip_set = set(skipped)
    todo = [c for c in missing if c not in skip_set]

    logger.info(
        "补缺阶段：今日缺口 %d 只（688/920 优先）｜上次进度 %d/%d %s｜本轮待补 %d 只、超次数跳过 %d 只",
        len(missing), prev_cursor, prev_total,
        "（同交易日 ⇒ 从剩余继续）" if same_day else "（新交易日 ⇒ 重算队列）",
        len(todo), len(skipped),
    )
    if skipped:
        logger.error("补缺跳过 %d 只（本日已尝试 %d 次仍无当日数据，多为北交所永久缺口）：%s",
                     len(skipped), _GAP_MAX_ATTEMPTS, ",".join(skipped[:10]))
    if not todo:
        _save_backfill_state(state_path, {
            "date": today, "total": prev_total or len(missing), "cursor": prev_cursor,
            "attempts": attempts, "pending": [],
            "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        })
        return {"total": len(missing), "ok": 0, "fail": 0, "today_cnt": 0,
                "skipped": len(skipped), "resumed_from": prev_cursor, "done": set()}

    ok = fail = today_cnt = 0
    done: set[str] = set()
    total = prev_total or len(missing)
    cursor = prev_cursor

    def _persist(pending: list[str]) -> None:
        _save_backfill_state(state_path, {
            "date": today, "total": total, "cursor": cursor, "attempts": attempts,
            "pending": pending, "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        })

    # 开工先落一次盘：即使「队列比落盘间隔还短」就被杀，「剩余哪些」也已可查
    _persist(todo)
    for i, ts_code in enumerate(todo, 1):
        symbol = ts_code.split(".")[0]
        try:
            records = adapter.get_kline_daily(symbol, start, expect_today=expect_today)
            if records and records[-1]["trade_date"] == today:
                upsert_kline_daily(db, ts_code, records)
                ok += 1
                today_cnt += 1
                done.add(ts_code)
            else:
                # 拿回来的数据不含当日 ⇒ 对「当日缺口」无效，记一次尝试
                fail += 1
                attempts[ts_code] = attempts.get(ts_code, 0) + 1
                logger.warning(
                    "补缺无效 %s：返回 %d 条、末行 %s ≠ 今日",
                    ts_code, len(records), records[-1]["trade_date"] if records else "-",
                )
        except Exception as exc:  # noqa: BLE001
            fail += 1
            attempts[ts_code] = attempts.get(ts_code, 0) + 1
            logger.error("补缺 FAIL %s: %s", ts_code, exc)
        cursor += 1
        # 每 5 只落一次盘：被杀最多丢 5 只进度
        if i % 5 == 0:
            _persist(todo[i:])
    _persist([c for c in todo if c not in done])
    logger.info(
        "补缺阶段完成：本轮 %d 只，其中当日落库 %d 只、无效/失败 %d 只（进度 %d/%d）",
        len(todo), ok, fail, cursor, total,
    )
    return {"total": len(missing), "ok": ok, "fail": fail, "today_cnt": today_cnt,
            "skipped": len(skipped), "resumed_from": prev_cursor, "done": done}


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
    # A1：条件带上 `empty` —— 返空已从 `ok` 拆出，只判 ok 会让「全市场返空」这一轮不重试
    if require_today and (res.get("ok") or res.get("empty")) and not res.get("today_cnt"):
        logger.error(
            "K线补拉首轮未覆盖当日（成功 %s 只 / 返空 %s 只 / 当日 %s 只）⇒ 触发有界重试 1 轮",
            res.get("ok"), res.get("empty", 0), res.get("today_cnt", 0),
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
    # A1（2026-10-03）：**取数返空单独计数**。原实现把 EMPTY 分支无条件并进 `ok`
    # ⇒ 失败恒 0、日志「成功 5571／失败 0」与实况不可分（09-30 实证：写 4 行却报 5571 成功）。
    # 返空 = 「适配器返回 []」，与「确实没有这只票」不可区分 ⇒ 必须独立量出来，供补缺轮消费。
    empty = 0
    empty_codes: list[str] = []
    # P0 新增：当日覆盖只数。仅看 rows>0 会把「跑完 74 分钟、全是 09-14~09-16 的旧数据」
    # 判成成功（09-17 实况：逐只 +0 条 / 当日 0 只，却无任何告警）⇒ 必须单独量「当日」。
    today = dt.date.today().strftime("%Y-%m-%d")
    today_cnt = 0
    # 盘后（≥15:30）传 expect_today=True：收盘后当日 K 线应到未到时由腾讯补尾日；
    # 盘中保持 False，避免半根 K 入账（宁缺毋滥）。对齐 job_posttrade 15:35 / 心跳 15:30 / 20:00 兜底语义。
    expect_today = dt.datetime.now().time() >= dt.time(15, 30)
    # 阶段一（本单 §三.1）：盘后全市场增量先补**当日缺口**。盘中 `expect_today=False` 时
    # 当日行本就不该存在 ⇒ 扫缺口纯属空跑，故只在盘后 + 全市场（非单只）路径启用。
    gap = {"total": 0, "ok": 0, "fail": 0, "today_cnt": 0, "skipped": 0, "resumed_from": 0,
           "done": set()}
    if expect_today and incremental_days > 0 and not symbol:
        gap = backfill_today_gaps(db, adapter, start, expect_today)
    done_codes = gap["done"]
    today_cnt += gap["today_cnt"]
    try:
        for stock in stocks:
            if stock.ts_code in done_codes:
                # 阶段一刚用**同一区间**拉过这只，重复拉取只会浪费网络配额（数据等价）
                ok += 1
                continue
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
                    ok += 1  # 只有真拿到行才计成功
                else:
                    empty += 1
                    empty_codes.append(stock.ts_code)
                    logger.info("EMPTY %s %s", stock.symbol, stock.name)
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("FAIL %s %s: %s", stock.symbol, stock.name, exc)
        logger.info(
            "日K拉取完成：成功 %d，返空 %d，失败 %d，写入 %d 行，含当日 %d 只"
            "（补缺阶段：缺口 %d 只 / 当日落库 %d 只 / 跳过 %d 只 / 上次进度 %d）",
            ok, empty, fail, rows, today_cnt,
            gap["total"], gap["today_cnt"], gap["skipped"], gap["resumed_from"],
        )
        # 结束断言（P0 要求③）：盘后本应拿到当日，若一只都没有 ⇒ ERROR（否则整轮"成功"是假象）
        # A1：进入条件补上 `empty` —— 全市场返空时 `ok` 已是 0，若仍只看 ok 会把最该报的
        # 「一只都没拿到」这一轮**静默跳过**（原实现靠「空也被算成 ok」歪打正着才触发）。
        if expect_today and (ok or empty) and today_cnt == 0:
            logger.error(
                "日K拉取结束但当日(%s)零覆盖：成功 %d 只 / 返空 %d 只，全部无当日数据"
                "（数据源未就绪 或 区间上界未含当日）⇒ 今日 K 线仍缺，需重试",
                today, ok, empty,
            )
        # A1：返空占比超阈值 ⇒ ERROR + 推送。返空**不是成功**；此刻 `ok` 只统计真拿到行的。
        if empty and empty / (ok + empty) > _EMPTY_ALERT_RATIO:
            logger.error(
                "日K返空占比过高：返空 %d / 成功 %d（%.1f%%，阈值 %.0f%%）⇒ 多为数据源未就绪。"
                "返空个股共 %d 只（前 30 只）：%s",
                empty, ok, 100.0 * empty / (ok + empty), 100.0 * _EMPTY_ALERT_RATIO,
                len(empty_codes), ",".join(empty_codes[:30]),
            )
            from app.services.push_service import push_message  # 延迟导入避免循环依赖

            push_message(
                "日K返空占比过高",
                f"{today} 日K拉取：返空 {empty} 只 / 成功 {ok} 只"
                f"（{100.0 * empty / (ok + empty):.1f}% > {100.0 * _EMPTY_ALERT_RATIO:.0f}%）。"
                f"返空个股 {len(empty_codes)} 只，前 30：{','.join(empty_codes[:30])}。"
                "请检查上游日K数据源是否就绪。",
            )
    finally:
        db.close()
    return {
        "ok": ok, "fail": fail, "rows": rows, "today": today, "today_cnt": today_cnt,
        # A1：返空单独回传（回执/告警用；`ok` 自此只含真拿到行的票）
        "empty": empty, "empty_codes": empty_codes,
        # 补缺阶段读数（回执/告警用：能区分「全表扫到没」与「缺口补没补」）
        "gap_total": gap["total"], "gap_ok": gap["ok"], "gap_fail": gap["fail"],
        "gap_skipped": gap["skipped"], "gap_resumed_from": gap["resumed_from"],
    }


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
