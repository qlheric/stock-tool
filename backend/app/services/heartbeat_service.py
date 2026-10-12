"""风控心跳聚合服务（DSH `20260923-1610` §二）—— **只读，零副作用**。

契约来源：豆包 `2026-09-23-r1-risk-heartbeat-design-doubao.md` §4.2（逐字段对齐）。
本模块只做「把已有留痕聚合成一个响应」，**不改任何 job 行为、不引入新的写入**。

数据源三处（全部现成）：
  ① `logs/data-<trading_date>.log` 的「任务开始/结束」包裹行（`jobs.py:_safe` 打）
     ⇒ `jobs[]` 的 `last_success` / `last_status`
  ② 同上日志的 `心跳 realtime_alert checked=…` 行（`realtime_alert_service._heartbeat_logged` 打）
     ⇒ `alert_heartbeat[]`
  ③ `alert_record` 表 ⇒ `today_alerts`

**「未知必须是未知」**（DSH 硬要求 3）：拿不到留痕一律 `unknown` / `null`，
**绝不用 0 冒充**「查过了、是 0」——两者在前端会长得一样绿。
"""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.request
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import LOG_DIR
from app.models.alert import AlertRecord
from app.models.news_flash import NewsFlash

# 心跳行（`realtime_alert_service._heartbeat_logged` 产出，字段顺序固定）
_HEARTBEAT_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \| \w+\s+\| "
    r"stocktool\.data\.realtime_alert \| 心跳 realtime_alert "
    r"checked=(?P<checked>-?\d+) triggered=(?P<triggered>-?\d+) "
    r"failed=(?P<failed>-?\d+) degraded=(?P<degraded>True|False)"
    # `covered` / `expected`（2026-09-24 派单 `20260924-0011` 追加）—— **刻意设为可选组**：
    # 追加日**之前**的旧行没有这两个字段，若做成必填 ⇒ 历史轮次**整段解析失败**
    # （等于「加个字段把旧留痕全丢了」，正是本面板要防的静默丢失）。
    # 缺字段 ⇒ 该组为 `None` ⇒ 上层透出 `null`（unknown），**不编 0**。
    r"(?: covered=(?P<covered>-?\d+) expected=(?P<expected>-?\d+))?"
)

# 任务包裹行（`jobs.py:_safe` 产出）
_WRAP_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \| \w+\s+\| "
    r"stocktool\.data\.jobs \| ========== 任务(?P<kind>开始|结束): (?P<name>.+?) =========="
)

# 任务异常行（`jobs.py:_safe` 的 except 分支）
_ERROR_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \| \w+\s+\| "
    r"stocktool\.data\.jobs \| 任务 (?P<name>.+?) 异常: "
)

# 情绪落库「缺行」状态行（`jobs._run_emotion_daily` 产出 · 派单 `20261004-0850`）
#
# **第三种可区分观测**：「当日该有行而没有（含被落库闸拒）」与「今日非交易日／本就没跑」
# 原先在观测量上**长得一样**（都只是「今天没这条」，无从区分）。这一行**只在**前一种情形产出
# ⇒ 读到即「该有而没有」的硬证据。正常日**不落此行** ⇒ 不误亮（本面板要消灭的正是那类同形）。
# `rejected_trade_date` = 被拒时 `calc_emotion` 给的行标签日（`-` = 没有）。
_EMOTION_GAP_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \| \w+\s+\| "
    r"stocktool\.data\.jobs \| 情绪落库缺行 "
    r"date=(?P<date>\S+) rows=(?P<rows>-?\d+) reason=(?P<reason>\S+) "
    r"legu_snapshot_date=(?P<snap>\S+) rejected_trade_date=(?P<rej>\S+)"
)

_TFMT = "%Y-%m-%d %H:%M:%S"

# 契约 job → 日志任务名口径（DSH `20260923-1610` §二；映射口径见回执 §契约冲突）
#
# ⚠ 两处与豆包 §4.2 契约**不一致**，已回报 DSH、**不擅自改它的契约**：
#   · `alert_scan` 不是独立 job，它是「盘中任务」内部的一步（但日志里**有**独立包裹行 ⇒ 可直取）
#   · `heartbeat` 走 `@task_logged`（只设 task_id、**不打包裹行**）⇒ 日志无留痕 ⇒ 恒 `unknown`
#   · `intraday` / `posttrade` 在日志里**没有**同名的整体包裹行（`@task_logged` 不落行）
#     ⇒ 取其**组成步骤**的最近一次「结束」作为口径（比整体 job 频率高，读数偏乐观，已回报）
_JOB_SPECS: list[tuple[str, int, tuple[str, ...]]] = [
    ("realtime_alert", 2, ("秒级实时预警",)),
    ("intraday", 3, ("盘中大单刷新", "预警扫描", "日内熔断检查", "模拟盘止损检查", "持仓信号推送")),
    ("posttrade", 60, ("盘后增量日K", "盘后行业资金流", "盘后融资融券", "盘后期货",
                       "盘后国际市场", "盘后指标联动")),
    ("alert_scan", 3, ("预警扫描",)),
    ("heartbeat", 5, ("心跳自检",)),
]

_HEARTBEAT_ROUNDS = 15   # 契约：秒级预警最近 15 轮

# 收盘静默点：盘中 job 过了它**本就不该再跑**。
#
# 没有这条，面板每天 15:00 后整屏红（实测：16:22 时 `realtime_alert` 报 `error`，
# 而它最后一轮 14:58 完全正常）——**判据必须知道「预期不该跑」**，
# 否则「正常静默」与「真挂了」长得一模一样，正是本面板要消灭的那类病。
# 静默点后**仅当当日已有成功留痕**才判 `ok`；全天没留痕仍是 `unknown`（不掩盖真故障）。
_QUIET_AFTER = {"realtime_alert": "15:05", "intraday": "15:05", "alert_scan": "15:05"}

# ---- dsh-cron「每日自检」健康面（2026-10-13 DSH 加 · 老大令「把它和同类日检接进 B 区块」）----
#
# **为什么必须走 dsh-cron API，而不是像 jobs[] 那样读日志**：
#   这些自检是 **dsh-cron 任务**（跑在 DSH 那侧），**不在本进程的调度器里** ⇒
#   `logs/data-<date>.log` 里**根本没有它们的「任务开始/结束」包裹行** ⇒ 现口径永远看不见它们。
#   它们的成败只留在 dsh-cron 的任务历史里 ⇒ 只能从那里取。
#
# **实证（2026-10-12 DSH 亲查）**：`22:32 知识库收尾自检` 近三次为
#   `10-09 missed（服务离线）→ 10-11 skipped（并发挤占）→ 10-12 error（台账校验 FAIL）`
#   ⇒ **自 10-09 起就没绿过，而没有任何人被告知** —— 与 9-23 事故同族（失败没人看见）。
#   这正是本面板存在的理由，所以在 B 区块给它一个位置。
_CRON_API = "http://127.0.0.1:19387/dsh-cron/tasks"
_CRON_TIMEOUT = 4.0
_CRON_MAX = 12
# 「每日型」= 分钟 数字 + 小时 数字 + 日/月 通配（含 1-5 这类工作日限定）；`*/N` 型（高频）不算。
_CRON_DAILY_RE = re.compile(r"^\d{1,2}\s+\d{1,2}\s+\*\s+\*\s+\*$")
# 只看「自检/核验」类：宁可窄（漏了不误亮），不宽（宽了会把一堆无关任务塞满 B 区块）
_CRON_KEYWORDS = ("自检", "核验", "巡检", "守卫", "治理")
# 日检的「超期」线：给 1.5 倍周期宽限（36h）。**不套 P2 的 周期×3**——
# 日检若用 ×3 = 3 天，「连续两晚没跑成」都还是绿的，正好放过我们要抓的那类。
_CRON_STALE_HOURS = 36.0


def _cron_daily_checks(now: dt.datetime) -> dict | None:
    """读 dsh-cron 任务表，筛出「每日型自检」并判超期/状态。**拿不到一律 None（unknown）**。

    铁律（与全模块一致）：**不编绿**。取不到 ⇒ `None`，由上层透出 `null`，
    前端按 P3 显示「未知（灰）」并写明原因 —— 绝不用空列表冒充「查过了、都没问题」。
    """
    try:
        req = urllib.request.Request(_CRON_API, headers={"accept": "application/json"})
        with urllib.request.urlopen(req, timeout=_CRON_TIMEOUT) as r:
            payload = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001  —— 网络/解析失败都只是「拿不到」，不是「没问题」
        return {"available": False, "reason": "%s: %s" % (type(exc).__name__, str(exc)[:120]), "items": []}

    tasks = payload.get("tasks") if isinstance(payload, dict) else payload
    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    if not isinstance(tasks, list):
        return {"available": False, "reason": "响应里没有 tasks 列表", "items": []}

    items: list[dict] = []
    for t in tasks:
        if not isinstance(t, dict):
            continue
        title = str(t.get("title") or "")
        sched = str(t.get("schedule") or "").strip()
        if not _CRON_DAILY_RE.match(sched):
            continue
        if not any(k in title for k in _CRON_KEYWORDS):
            continue
        last_at_ms = t.get("lastRunAt")
        last_run = None
        minutes_ago = None
        if last_at_ms:
            try:
                last_run_dt = dt.datetime.fromtimestamp(last_at_ms / 1000.0)
                last_run = last_run_dt.strftime(_TFMT)
                minutes_ago = int((now - last_run_dt).total_seconds() // 60)
            except (TypeError, ValueError, OverflowError, OSError):
                last_run, minutes_ago = None, None
        st = str(t.get("lastStatus") or "")
        # 判据（顺序即优先级）：报错 > 没跑成 > 无留痕 > 超期 > 正常
        if st == "error":
            verdict = "error"
        elif st in ("missed", "skipped", "timeout"):
            verdict = "warn"
        elif last_run is None:
            verdict = "unknown"
        elif minutes_ago is not None and minutes_ago > _CRON_STALE_HOURS * 60:
            verdict = "stale"
        else:
            verdict = "ok"
        items.append({
            "id": t.get("id"),
            "title": title,
            "schedule": sched,
            "last_run": last_run,          # 拿不到 ⇒ null（**不编 0**）
            "last_status": st or None,
            "minutes_ago": minutes_ago,
            "status": verdict,
            "active": t.get("status") == "active",
        })

    # 差的排前面（error → warn → stale → unknown → ok），同档按越久没跑越前
    order = {"error": 0, "warn": 1, "stale": 2, "unknown": 3, "ok": 4}
    items.sort(key=lambda x: (order.get(x["status"], 9), -(x["minutes_ago"] or 0)))
    return {
        "available": True,
        "reason": None,
        "source": _CRON_API,
        "stale_after_hours": _CRON_STALE_HOURS,
        "items": items[:_CRON_MAX],
        "matched": len(items),
        "shown": min(len(items), _CRON_MAX),
    }


def _log_path(trading_date: str) -> Path:
    """当日日志路径（`logging.DayRotatingFileHandler` 的落点命名）。"""
    return Path(LOG_DIR) / f"data-{trading_date.replace('-', '')}.log"


def _read_sources(trading_date: str) -> tuple[dict, list[dict], dict, dict | None]:
    """解析当日日志，返回 `(job 状态, 心跳轮次, 异常时刻, 情绪缺行)`。

    日志缺失（非交易日 / 尚未开跑）⇒ 全部返回空 ⇒ 上层自然落到 `unknown`。
    口径：**按文件名取当日**，不取「最新日志」——避免 T-1 的读数被当成今天的
    （`v1.8.72①`「任务时点 vs 数据源就绪刻」同族：日期必须取自**这一块自己的源**）。

    第 4 项 `gap`（派单 `20261004-0850`）：当日**情绪落库缺行**状态，无该行 ⇒ `None`
    （**不编造 `{"rows": 0}`** —— 「没有缺行观测」与「缺了、行数 0」不是一回事）。
    """
    path = _log_path(trading_date)
    job_last: dict[str, dict] = {}      # 任务名 → {开始/结束 时刻}
    err_at: dict[str, str] = {}         # 任务名 → 最近异常时刻
    rounds: list[dict] = []
    gap: dict | None = None             # 当日最近一条「情绪落库缺行」

    if not path.exists():
        return job_last, rounds, err_at, gap

    # ponytail: 全量逐行读，单文件 ~1.5MB / <100ms；若日志增长到 >50MB 改成 tail 分块
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _WRAP_RE.match(line)
            if m:
                slot = job_last.setdefault(m["name"], {})
                slot["end" if m["kind"] == "结束" else "start"] = m["ts"]
                continue
            m = _ERROR_RE.match(line)
            if m:
                err_at[m["name"]] = m["ts"]
                continue
            m = _HEARTBEAT_RE.match(line)
            if m:
                rounds.append({
                    "round_time": m["ts"],
                    "checked": int(m["checked"]),
                    "triggered": int(m["triggered"]),
                    "failed": int(m["failed"]),
                    "degraded": m["degraded"] == "True",
                    # 旧行无此二字段 ⇒ `None`（unknown），**不编 0**
                    "covered": int(m["covered"]) if m["covered"] is not None else None,
                    "expected": int(m["expected"]) if m["expected"] is not None else None,
                })
                continue
            m = _EMOTION_GAP_RE.match(line)
            if m:
                # 取**当日最后一条**（同日若跑了多次落库，以最新为准）
                gap = {
                    "ts": m["ts"],
                    "date": m["date"],
                    "rows": int(m["rows"]),
                    "reason": m["reason"],
                    "legu_snapshot_date": None if m["snap"] == "-" else m["snap"],
                    "rejected_trade_date": None if m["rej"] == "-" else m["rej"],
                }

    return job_last, rounds[-_HEARTBEAT_ROUNDS:], err_at, gap


def _classify(last_end: str | None, last_err: str | None, period_min: int,
              now: dt.datetime, quiet_after: str | None = None) -> str:
    """`ok` / `warn` / `error` / `unknown` —— **无留痕即 `unknown`，不是 `ok`**。

    阈值：≤2×周期 = `ok`；≤6×周期 = `warn`（滞后但还活着）；超出 = `error`。
    `quiet_after` 见 `_QUIET_AFTER`（收盘静默）。
    """
    if last_end is None:
        return "unknown"
    if last_err is not None and last_err > last_end:
        return "error"
    if quiet_after and now.strftime("%H:%M") > quiet_after \
            and last_end[:10] == now.date().isoformat():
        return "ok"          # 已过静默点且当日跑过 ⇒ 不再按周期计龄
    try:
        age_min = (now - dt.datetime.strptime(last_end, _TFMT)).total_seconds() / 60.0
    except ValueError:
        return "unknown"
    if age_min <= period_min * 2:
        return "ok"
    if age_min <= period_min * 6:
        return "warn"
    return "error"


def _scheduler_alive_at() -> str | None:
    """调度器最后心跳时刻（派单 `20260924-0011` §二 `scheduler.alive_at`）。

    来源：`logs/scheduler_alive.txt`，由 `main.py` 启动时写一次、`collectors/jobs.py` 定期续写，
    内容形如 `2026-09-24 08:15:00 pid=23112`。
    拿不到文件 / 首行无时间戳 ⇒ **`None`（unknown），不编时刻** —— 与「服务真活着」不得混同。
    """
    p = Path(LOG_DIR) / "scheduler_alive.txt"
    try:
        first = p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
    except (OSError, IndexError):
        return None
    m = re.match(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", first)
    return m["ts"] if m else None


def get_overview(db) -> dict:
    """聚合心跳总览（**只读**）。字段严格按豆包 §4.2 契约，冲突处见模块头注释。"""
    now = dt.datetime.now()
    as_of = now.strftime(_TFMT)
    trading_date = now.date().isoformat()

    job_last, rounds, err_at, emotion_gap = _read_sources(trading_date)

    jobs: list[dict] = []
    for name, period_min, task_names in _JOB_SPECS:
        # 取该 job 名下**最近**的一次「任务结束」（多步骤 job 取最晚那步）
        ends = [job_last[t]["end"] for t in task_names if job_last.get(t, {}).get("end")]
        last_end = max(ends) if ends else None
        last_err = err_at.get(name)
        if last_err is None:
            errs = [err_at[t] for t in task_names if t in err_at]
            last_err = max(errs) if errs else None
        jobs.append({
            "name": name,
            "period_min": period_min,
            "last_success": last_end,          # 拿不到 ⇒ null（**不编 0**）
            "last_status": _classify(last_end, last_err, period_min, now,
                                     _QUIET_AFTER.get(name)),
        })

    # 秒级预警今日计数（数据源③：alert_record 表）
    today_prefix = f"{trading_date}%"
    n_today, last_at = db.execute(
        select(func.count(AlertRecord.id), func.max(AlertRecord.triggered_at))
        .where(AlertRecord.content.like("[实时止损]%"),
               AlertRecord.triggered_at.like(today_prefix))
    ).one()
    n_today = int(n_today or 0)

    # 心跳轮次可用性：**0 轮 ≠ 正常**——旧版服务不写该行、或服务没跑，都会是 0 轮
    if not rounds:
        hb_status = "unknown"
    else:
        newest = dt.datetime.strptime(rounds[-1]["round_time"], _TFMT)
        hb_status = "stale" if (now - newest).total_seconds() > 15 * 60 else "ok"

    # ---- 秒级预警：结构化状态（派单 `20260924-0011` §二）----
    # 取**最近一轮**留痕为当前状态；无留痕 ⇒ 全 `None`（unknown），**不编 0**。
    last_round = rounds[-1] if rounds else None
    ra_covered = last_round["covered"] if last_round else None
    ra_expected = last_round["expected"] if last_round else None
    ra_degraded = last_round["degraded"] if last_round else None
    # 「最近一次**成功**（非「跑过」）」= 最近一轮 `failed == 0`
    ra_last_success = next((r["round_time"] for r in reversed(rounds) if r["failed"] == 0), None)
    # **判据同源自检**（硬要求 2 的可核形式）：`degraded` 必须恒等于 `covered < expected`。
    # 任一为 `None` ⇒ `None`（unknown）—— **不因缺数据就报 True/False 冒充结论**。
    # 这一格的意义：若谁日后另写一套 degraded 判据，此格立刻翻 False。
    ra_consistent = None
    if None not in (ra_covered, ra_expected, ra_degraded):
        ra_consistent = (ra_degraded == (ra_covered < ra_expected))

    last_flash = db.execute(select(func.max(NewsFlash.publish_time))).scalar()

    return {
        "as_of": as_of,
        "trading_date": trading_date,
        "alert_heartbeat": rounds,
        "alert_heartbeat_status": hb_status,   # 契约外**新增**（不删不改原字段）——「未知」必须有处可放
        # 秒级预警结构化状态（派单 `20260924-0011`；**纯只读透出，不接任何门/任何 if**）
        "realtime_alert": {
            "last_success_at": ra_last_success,
            "covered": ra_covered,
            "expected": ra_expected,
            "degraded": ra_degraded,
            "degraded_criterion_consistent": ra_consistent,
            "rounds_observed": len(rounds),
        },
        # 情绪落库缺行（派单 `20261004-0850`；**纯只读透出，不接任何门/任何 if**）
        # `null` = 当日**没有**缺行观测（正常日不落该行 ⇒ 不误亮）；非 null = 该有行而没有。
        "emotion_gap": emotion_gap,
        # dsh-cron 每日自检（2026-10-13 DSH 加 · 老大令）；拿不到 ⇒ 内部 available=False ⇒ 面板显「未知（灰）」
        "cron_checks": _cron_daily_checks(now),
        "scheduler": {"alive_at": _scheduler_alive_at()},
        "news_flash": {"last_publish_at": last_flash},
        "jobs": jobs,
        "today_alerts": {"count": n_today, "last_at": last_at},
        "today_log_checked": sum(r["checked"] for r in rounds),
        "frontend_token_ref": "env-only",
    }
