# -*- coding: utf-8 -*-
"""决策日志服务：**追加式写入 ＋ 已实现收益回填 ＋ 同标的反思注入**（2026-09-28 立 · MVP）。

派单 `20260928-1450` · 字段级 spec `2026-09-28-decision-log-reflection-loop-spec-dsh.md`（老大已拍）。

## 三件事，各一条函数入口
| # | 事 | 入口 | 边界 |
|:--|:--|:--|:--|
| ① | 写入一条决策 | `append_decision()` | **只追加**；决策字段事后走 `apply_backfill()` 必被拒 |
| ② | 回填已实现收益 | `compute_backfill()` / `run_backfill()` | 只用 `decided_at` **之后**的数据；整段不可成交 ⇒ `void` |
| ③ | 同标的反思注入 | `build_decision_context()` | **只注入、绝不回写**；`inject=False` 即回测用（关注入） |

## 三条 A 股硬口径（spec §三，**不许照搬美股**）
1. **基准默认中证全指**（`BENCH_DEFAULT = 000985.SH`，新浪符号 `sh000985`）⇒ `alpha = raw − bench`；
2. **收益按可成交价**：复用 `app.quant.market_rules.can_buy_at()`（一字板/涨停买不进 ⇒ 不记收益，
   该模块的 `_rounding_for` 已按北交所 ROUND_DOWN / 其它板 HALF_UP 与官方池对齐）；
3. **防泄漏**：K 线只取 `trade_date > 决策日`（SQL 层过滤，见 `_read_klines_after`）。

## 口径声明（写死，供复核对账）
- **入场**：决策日 `D` 之后 `horizon_days` 个交易日内的**首个可成交日**，`fill_price = 该日收盘`；
- **出场**：入场后第 `horizon_days` 个交易日收盘；
- **`raw = close(exit)/close(entry) − 1`**，`bench_ret` 取**同两个交易日**的基准收盘比值 − 1；
- **`void`**：`D` 后满 `horizon_days` 个交易日仍无一日可成交 ⇒ `void_reason='no_tradable_entry'`；
- **未满窗口**（K 线还没走到能判）⇒ **保持 `pending`**、不报错 —— 这是**正常态**，与故障显式区分
  （同 `job_replay_label_backfill` 的静默契约；复扫幂等，故不会被算成「漏填」）。
- 基准取不到 ⇒ `bench_ret`/`alpha` 留 `NULL` 并在 `data_src` 记 `bench_missing`，**不编数**。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Callable, Iterable

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.decision_log import DecisionLog
from app.quant.market_rules import can_buy_at

logger = get_logger("decision_log", "data")

# ---------- 枚举与常量 ----------

DIRECTIONS = ("BUY", "HOLD", "SELL", "AVOID")
# ⚠️ spec 只说「枚举固定」未逐值列出，此四档为**待 DSH 确认项**（见交付件 §待确认）。
RATINGS = ("A", "B", "C", "D")
SOURCES = ("human", "agent", "strategy")

REFLECTION_N = 5  # 注入的「最近已实现决策」条数（spec §二③ 定 N=5）

BENCH_DEFAULT = "000985.SH"  # 中证全指
BENCH_SINA = {
    "000985.SH": "sh000985",  # 中证全指
    "000300.SH": "sh000300",  # 沪深300（可选替代）
}

# **append-only 的机械边界**：`apply_backfill()` 只接受这两个集合的差集为空，否则直接抛。
# 判据「代码里不存在决策字段的 UPDATE」= `set(updates) - BACKFILL_FIELDS == ∅`（唯一收口点）。
DECISION_FIELDS = frozenset({
    "decided_at", "code", "name", "direction", "rating", "strategy_id",
    "strategy_version", "signals", "entry_plan", "horizon_days", "source",
    "run_id", "reason", "confidence", "refs",
})
BACKFILL_FIELDS = frozenset({
    "status", "realized_ret_raw", "bench_code", "bench_ret", "alpha",
    "exit_at", "fill_price", "backfilled_at", "data_src", "void_reason",
})


def _now_iso() -> str:
    """本地实测刻（ISO 含时区，秒精度）。凡写时间戳一律走这里，禁手搓未来戳。"""
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------- ① 追加写入 ----------


def _as_json(value, *, kind: str) -> str:
    """字典/列表原样序列化；已是字符串则按 JSON 校验后原样留（保证入表即可解析）。"""
    if value is None:
        return "[]" if kind == "array" else "{}"
    if isinstance(value, str):
        parsed = json.loads(value)  # 语法错就当场抛，不留坏 JSON
    else:
        parsed = value
    ok = isinstance(parsed, list) if kind == "array" else isinstance(parsed, dict)
    if not ok:
        raise ValueError(f"{kind} 字段要求 JSON {'数组' if kind == 'array' else '对象'}，收到 {type(parsed).__name__}")
    return value if isinstance(value, str) else json.dumps(parsed, ensure_ascii=False)


def _check_decided_at(value: str) -> str:
    """`decided_at` 必须是**带时区的实测 ISO**（spec §二「禁占位符」）。

    只认 `datetime.fromisoformat` 且 `tzinfo is not None` —— 把「手搓日期」「无时区裸戳」
    在入口挡掉（`20260927-1918` 那类「未来戳/占位符」事故的成本远高于一次校验）。
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("decided_at 必填且为带时区的 ISO 字符串")
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"decided_at 不是合法 ISO：{value!r}（{exc}）") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"decided_at 必须含时区偏移（防占位符/裸戳）：{value!r}")
    return value


def append_decision(
    db: Session,
    *,
    code: str,
    direction: str,
    decided_at: str,
    horizon_days: int,
    name: str = "",
    rating: str = "",
    strategy_id: str = "",
    strategy_version: str = "",
    signals=None,
    entry_plan=None,
    source: str = "agent",
    run_id: str = "",
    reason: str = "",
    confidence: int | None = None,
    refs=None,
) -> DecisionLog:
    """追加一条决策行（**本模块唯一 INSERT 入口**）。返回落库后的 ORM 行。

    校验全部在**入口**（方向枚举 / 持有期 > 0 / 置信度 0–100 / JSON 形状 / 时区戳）
    —— 坏数据一旦入库就要靠 DELETE 收拾，而本表是只追加台账。
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"direction 必须是 {DIRECTIONS} 之一，收到 {direction!r}")
    if rating and rating not in RATINGS:
        raise ValueError(f"rating 必须是 {RATINGS} 之一，收到 {rating!r}")
    if source and source not in SOURCES:
        raise ValueError(f"source 必须是 {SOURCES} 之一，收到 {source!r}")
    if not isinstance(horizon_days, int) or horizon_days <= 0:
        raise ValueError(f"horizon_days 必须是正整数，收到 {horizon_days!r}")
    if confidence is not None and not (0 <= int(confidence) <= 100):
        raise ValueError(f"confidence 必须落在 0–100，收到 {confidence!r}")
    if not code:
        raise ValueError("code 必填（ts_code，K 线 join 键）")

    row = DecisionLog(
        decided_at=_check_decided_at(decided_at),
        code=code,
        name=name,
        direction=direction,
        rating=rating,
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        signals=_as_json(signals, kind="object"),
        entry_plan=_as_json(entry_plan, kind="object"),
        horizon_days=int(horizon_days),
        source=source,
        run_id=run_id,
        reason=reason,
        confidence=None if confidence is None else int(confidence),
        refs=_as_json(refs, kind="array"),
        status="pending",
        data_src="",
        void_reason="",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ---------- ② 回填 ----------


def apply_backfill(db: Session, row: DecisionLog, updates: dict) -> bool:
    """回填写入的**唯一出口** —— 决策字段一经触碰即抛（append-only 的机械闸门）。

    返回 `True` 表示真写入；`False` = 该行已不是 `pending`（幂等跳过，不覆盖既有结论）。
    """
    unknown = set(updates) - BACKFILL_FIELDS
    if unknown:
        raise ValueError(
            f"回填只许写回填列，拒绝写决策字段：{sorted(unknown)}"
            f"（append-only：决策字段事后不得回改）"
        )
    if row.status != "pending":
        return False
    for key, value in updates.items():
        setattr(row, key, value)
    db.commit()
    return True


def _read_klines_after(db: Session, code: str, after_date: str) -> list[dict]:
    """取 `code` 在 `after_date` **之后**的日 K（升序）—— 防泄漏的**唯一** K 线入口。

    过滤写在 SQL 里（`trade_date > :after`），不是「取回来再筛」：调用方拿到的列表
    本身就不含决策日及更早的数据，没法「不小心用上」。
    """
    from app.core.database import SessionLocal

    own = db is None
    sess = SessionLocal() if own else db
    try:
        from app.models.kline import KlineDaily

        rows = (
            sess.query(KlineDaily)
            .filter(KlineDaily.ts_code == code, KlineDaily.trade_date > after_date)
            .order_by(KlineDaily.trade_date.asc())
            .all()
        )
        return [
            {"trade_date": r.trade_date, "close": r.close, "pre_close": r.pre_close}
            for r in rows
        ]
    finally:
        if own:
            sess.close()


def _read_bench_local(db: Session, bench_code: str) -> list[dict]:
    """本地库里的基准序列（若该基准曾被落库）。本项目指数**默认不落库** ⇒ 多数情况为空。"""
    from app.core.database import SessionLocal

    own = db is None
    sess = SessionLocal() if own else db
    try:
        from app.models.kline import KlineDaily

        rows = (
            sess.query(KlineDaily)
            .filter(KlineDaily.ts_code == bench_code)
            .order_by(KlineDaily.trade_date.asc())
            .all()
        )
        return [{"trade_date": r.trade_date, "close": r.close} for r in rows]
    finally:
        if own:
            sess.close()


def _fetch_bench_online(sina_symbol: str, start: str, end: str) -> list[dict]:
    """在线取基准日线（新浪，复用 `AkshareAdapter.get_index_daily`，带 3 次重试）。

    本项目指数不落库、只能在线取（先例：`app/services/portfolio_backtest_service.py:12`）。
    失败一律**返回空**而不是抛 —— 回填 job 不该因为一个外部源抖动就整轮失败。
    """
    from app.collectors.akshare_adapter import AkshareAdapter

    recs = AkshareAdapter().get_index_daily(sina_symbol, start, end) or []
    return [{"trade_date": r["trade_date"], "close": r["close"]} for r in recs]


def load_bench_series(
    db: Session,
    bench_code: str,
    start: str,
    end: str,
    *,
    fetcher: Callable[[str, str, str], list[dict]] | None = None,
) -> tuple[list[dict], str]:
    """解析基准序列，返回 `(rows, data_src)`。**本地优先、在线兜底**，两者都没有则空。

    `start`/`end` 在一次回填里是**固定跨度**（见 `run_backfill`）⇒ 一次网络取数服务整批，
    不会「一行决策一次请求」。
    """
    local = _read_bench_local(db, bench_code)
    if local:
        return local, "kline_daily"
    sina = BENCH_SINA.get(bench_code)
    if not sina:
        return [], "bench_missing"
    try:
        rows = (fetcher or _fetch_bench_online)(sina, start, end)
    except Exception as exc:  # noqa: BLE001 —— 外部源抖动不得打断整轮回填
        logger.warning("基准 %s 在线取数失败: %s", bench_code, exc)
        return [], "bench_missing"
    return rows, (f"sina:{sina}" if rows else "bench_missing")


def _slice(rows: Iterable[dict], start: str, end: str) -> list[dict]:
    """闭区间切片（`trade_date` 为 `YYYY-MM-DD` 字符串，可直接比较）。"""
    return [r for r in rows if start <= r["trade_date"] <= end]


def compute_backfill(
    row: DecisionLog,
    *,
    kline_reader: Callable[[str, str], list[dict]],
    bench_reader: Callable[[str, str], list[dict]],
    bench_code: str = BENCH_DEFAULT,
    now: str | None = None,
) -> dict | None:
    """算一条决策的回填值。**纯函数式**（数据全靠注入的 reader 拿，便于探针取证）。

    返回 `dict` = 要写回的行；返回 `None` = **窗口未满**（保持 `pending`，正常态）。
    `kline_reader(code, after_date)` / `bench_reader(start, end)` 是**两个注入点**：
    验收判据「防泄漏能红」就靠替换 `kline_reader` 为「含决策日」的漏版本来对照。
    """
    decided_date = row.decided_at[:10]
    horizon = int(row.horizon_days)
    bars = kline_reader(row.code, decided_date)

    # 入场搜索窗 = D 之后的前 horizon 个交易日（spec：整段不可成交 ⇒ void）
    entry_idx = None
    for i, bar in enumerate(bars[:horizon]):
        if bar["close"] is None:
            continue
        if can_buy_at(bar["close"], bar["pre_close"], row.code):
            entry_idx = i
            break

    if entry_idx is None:
        if len(bars) >= horizon:
            return {
                "status": "void",
                "void_reason": "no_tradable_entry",
                "bench_code": bench_code,
                "data_src": "kline_daily",
                "backfilled_at": now or _now_iso(),
            }
        return None  # 窗口未满：等 K 线走到能判，保持 pending

    exit_idx = entry_idx + horizon
    if exit_idx >= len(bars):
        return None  # 出场日还没到

    entry, exit_bar = bars[entry_idx], bars[exit_idx]
    raw = exit_bar["close"] / entry["close"] - 1.0

    bench_rows = bench_reader(entry["trade_date"], exit_bar["trade_date"])
    bench_by_date = {r["trade_date"]: r["close"] for r in bench_rows if r["close"]}
    b_in, b_out = bench_by_date.get(entry["trade_date"]), bench_by_date.get(exit_bar["trade_date"])
    src = "kline_daily"
    bench_ret = alpha = None
    if b_in and b_out:
        bench_ret = b_out / b_in - 1.0
        alpha = raw - bench_ret  # spec §三.1：alpha = 个股收益 − 基准收益
    else:
        src = "kline_daily|bench_missing"  # 取不到就留 NULL 并留痕，**不编数**

    return {
        "status": "realized",
        "fill_price": entry["close"],
        "exit_at": exit_bar["trade_date"],
        "realized_ret_raw": raw,
        "bench_code": bench_code,
        "bench_ret": bench_ret,
        "alpha": alpha,
        "data_src": src,
        "void_reason": "",
        "backfilled_at": now or _now_iso(),
    }


def run_backfill(
    db: Session | None = None,
    *,
    today: str | None = None,
    bench_code: str = BENCH_DEFAULT,
    fetcher=None,
    kline_reader=None,
) -> dict:
    """回填 job 主体：扫 `status='pending'` 且 `decided_at + horizon_days ≤ today` 的行。

    **选样口径**：`decided_at` 的日期部分 + `horizon_days` 自然日 ≤ 今日（粗筛，
    真正的窗口判据在 `compute_backfill` —— 那里按**交易日**数，粗筛只保证不漏样）。
    返回读数（`scanned`/`realized`/`void`/`still_pending`/`bench_missing`/`data_src`），供 job 记日志。
    """
    from app.core.database import SessionLocal

    own = db is None
    sess = SessionLocal() if own else db
    try:
        today = today or dt.date.today().isoformat()
        rows = (
            sess.query(DecisionLog)
            .filter(DecisionLog.status == "pending")
            .order_by(DecisionLog.decided_at.asc())
            .all()
        )
        # 粗筛：决策日 + horizon 自然日 ≤ 今日（自然日 ≥ 交易日 ⇒ 只多不少）
        candidates = [r for r in rows if _plus_days(r.decided_at[:10], int(r.horizon_days)) <= today]

        out = {"scanned": len(rows), "candidates": len(candidates),
               "realized": 0, "void": 0, "still_pending": 0, "bench_missing": 0, "data_src": ""}
        if not candidates:
            return out

        kreader = kline_reader or (lambda code, after: _read_klines_after(sess, code, after))
        bench_rows, bench_src = load_bench_series(
            sess, bench_code,
            min(r.decided_at[:10] for r in candidates), today,
            fetcher=fetcher,
        )
        breader = lambda a, b: _slice(bench_rows, a, b)  # noqa: E731 —— 闭包即该批的基准视图

        for row in candidates:
            updates = compute_backfill(
                row, kline_reader=kreader, bench_reader=breader, bench_code=bench_code
            )
            if updates is None:
                out["still_pending"] += 1
                continue
            if apply_backfill(sess, row, updates):
                out[updates["status"]] = out.get(updates["status"], 0) + 1
                if updates["status"] == "realized" and updates.get("alpha") is None:
                    out["bench_missing"] += 1
        out["data_src"] = bench_src
        return out
    finally:
        if own:
            sess.close()


def _plus_days(date_iso: str, days: int) -> str:
    """`YYYY-MM-DD` + N 自然日。"""
    return (dt.date.fromisoformat(date_iso) + dt.timedelta(days=days)).isoformat()


# ---------- ③ 反思注入 ----------


def reflection_of(row: DecisionLog) -> str:
    """由**已实现结果**生成反思段（**纯函数** ⇒ 天然「只读日志、不回写」）。

    派生数纪律（spec §五）：百分比**附算式**，不裸给数字。
    """
    raw, alpha = row.realized_ret_raw, row.alpha
    if raw is None:
        return (
            f"{row.direction} 决策未取到可成交收益（{row.void_reason or '数据缺失'}），"
            f"**不计入评分**"
        )
    held = f"持有 {row.horizon_days} 交易日"
    if alpha is None:
        return f"{held}后 收益 {raw:+.2%}（算式：close_exit/close_entry − 1）；基准缺失 ⇒ alpha 不计"
    verdict = "跑赢基准" if alpha > 0 else ("跑输基准" if alpha < 0 else "与基准持平")
    return (
        f"{held}后 收益 {raw:+.2%}、超额 {alpha:+.2%}"
        f"（算式：raw − bench，bench {row.bench_ret:+.2%}）⇒ {verdict}"
    )


def build_decision_context(
    db: Session, code: str, *, inject: bool = True, n: int = REFLECTION_N
) -> str:
    """产生新决策时，拼「该标的最近 N 条已实现决策 ＋ 反思」前缀。

    - **`inject=False` 即回测口径**（spec §二③：回测时关闭注入，否则构成前视）；
    - 无历史复盘的标的返回 `""`（注入面为空 = 新标的，不是错误）；
    - **绝不写回决策日志**：本函数全程只读，返回值是调用方的上下文片段。
    """
    if not inject:
        return ""
    rows = (
        db.query(DecisionLog)
        .filter(DecisionLog.code == code, DecisionLog.status == "realized")
        .order_by(DecisionLog.decided_at.desc())
        .limit(n)
        .all()
    )
    if not rows:
        return ""
    lines = [f"【{code} 同标的近期决策复盘（只读注入 · 最近 {len(rows)} 条）】"]
    for r in reversed(rows):  # 时间正序，便于人读
        lines.append(
            f"- {r.decided_at[:10]} {r.direction}"
            f"{f'（{r.reason}）' if r.reason else ''}：{reflection_of(r)}"
        )
    lines.append("（以上为**历史真实结果**，供参照；决策日志只追加，不得据此回写）")
    return "\n".join(lines)
