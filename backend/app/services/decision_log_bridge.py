# -*- coding: utf-8 -*-
"""选股 → 决策日志 的**接线桥**（2026-10-10 立 · 治「decision_log 一行都没有」）。

## 为什么需要它
实测（2026-10-10）：`decision_log` **0 行**、`trade_journal` **0 行** —— 表在、服务在、
回填 job 也在，但 **`append_decision()` 除自己的单测外从未被生产代码调用** ⇒ 桥缺一段。
而"为什么"其实**早已在** `tail_pick.reasons` 里存在 ⇒ 只差把它写进台账。

## 边界（照抄 decision_log_service 的纪律）
- **只追加**：本模块只调 `append_decision()`，**绝不 UPDATE 决策字段**（回填走 `run_backfill` ✓）。
- **幂等**：重复跑同一天**不产生重复行** —— 判据是「同日 + 同 code + 同 source 已有行」⇒ 跳过。
  （台账是 append-only ⇒ 幂等只能靠**先查后写**，不能靠 upsert。）
- **不编数**：字段取不到就留空/用默认；`reasons` 取不到就 `signals={}`。
- **不抛**：调用方（晚间 job）不得因为它失败而中断 ⇒ 本模块内部消化异常并返回计数。

## 字段映射
| 决策字段 | 来源 |
|:--|:--|
| `code` | `ts_code` |
| `direction` | `direction` 大写；不在 `BUY/HOLD/SELL/AVOID` 内 ⇒ `HOLD` |
| `confidence` | `score`（夹到 0–100） |
| `signals` | `{"reasons": [...], "score":…, "factors":…}` |
| `entry_plan` | `{"entry": entry_price, "stop": stop_price, "risk_pct": risk_pct}` |
| `reason` | `reasons` 用「；」连成一句 |
| `strategy_id` | `tail_bao` / `morning_bao`（两宝各一） |
| `horizon_days` | 5（两宝表格里都有 `pct_1d/3d/5d`，取 5 日窗口） |
| `source` | `strategy`（枚举只认 human/agent/strategy） |
"""
from __future__ import annotations

import datetime as dt

from app.core.logging import get_logger
from app.core.database import SessionLocal
from app.models.decision_log import DecisionLog

logger = get_logger("decision_bridge", "data")

DIRECTIONS = ("BUY", "HOLD", "SELL", "AVOID")
HORIZON_DAYS = 5

# 两宝各一张表 + 各自的口径来源标记
SOURCES = (
    ("tail_pick", "tail_bao", "尾盘宝"),
    ("morning_pick", "morning_bao", "早盘宝"),
)


def _iso_now() -> str:
    """带时区的实测刻（append_decision 硬要求：无时区会被入口拒掉）。"""
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _clamp(v, lo=0, hi=100):
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, n))


def _load_reasons(v):
    """`reasons` 列可能是 JSON 字符串，也可能是 list；坏值⇒空。"""
    import json

    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, str) and v.strip():
        try:
            p = json.loads(v)
            return [str(x) for x in p] if isinstance(p, list) else []
        except Exception:
            return []
    return []


def _load_json(v):
    import json

    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str) and v.strip():
        try:
            return json.loads(v)
        except Exception:
            return {}
    return {}


def append_picks_for(date: str, *, db=None) -> dict:
    """把 `date` 当天两宝的选股写成决策行（**幂等**）。返回分类计数。

    返回 `{"tail": {"new":n,"skip":m}, "morning": {...}, "errors": [...]}`
    """
    from sqlalchemy import text

    from app.services.decision_log_service import append_decision

    own = db is None
    db = db or SessionLocal()
    out = {"tail": {"new": 0, "skip": 0}, "morning": {"new": 0, "skip": 0}, "errors": []}
    try:
        for table, sid, label in SOURCES:
            key = "tail" if sid == "tail_bao" else "morning"
            try:
                rows = db.execute(text("select * from %s where pick_date = :d" % table),
                                  {"d": date}).mappings().all()
            except Exception as exc:  # noqa: BLE001
                # 表可能不存在（morning_pick 的日期列名不一定是 pick_date）⇒ 换 trade_date 再试
                try:
                    rows = db.execute(text("select * from %s where trade_date = :d" % table),
                                      {"d": date}).mappings().all()
                except Exception:
                    out["errors"].append("%s 读不到：%s" % (table, str(exc)[:80]))
                    continue
            for r in rows:
                code = str(r.get("ts_code") or r.get("symbol") or "")
                if not code:
                    continue
                # 幂等：同日同码同源已有行 ⇒ 跳过（append-only ⇒ 先查后写）。
                # ⚠️ 键用 `run_id`（= "<source>:<选股日>"）而不是 `decided_at`：
                #   `decided_at` 是**写入时的真实刻**，补历史某天时它绝不等于该历史日 ⇒
                #   用 decided_at 做键会在【补跑】时重复写入（2026-10-10 由测试当场抓出 ✓）。
                run_key = "%s:%s" % (sid, date)
                try:
                    n = db.query(DecisionLog).filter(
                        DecisionLog.code == code,
                        DecisionLog.strategy_id == sid,
                        DecisionLog.run_id == run_key,
                    ).count()
                except Exception:
                    n = 0
                if n:
                    out[key]["skip"] += 1
                    continue
                reasons = _load_reasons(r.get("reasons"))
                d = str(r.get("direction") or "").upper()
                if d not in DIRECTIONS:
                    d = "HOLD"
                try:
                    append_decision(
                        db,
                        code=code,
                        direction=d,
                        decided_at=_iso_now(),
                        horizon_days=HORIZON_DAYS,
                        name=str(r.get("name") or ""),
                        strategy_id=sid,
                        strategy_version="v1",
                        signals={"reasons": reasons, "score": r.get("score"),
                                 "direction_raw": r.get("direction"), "factors": _load_json(r.get("factors"))},
                        entry_plan={"entry": r.get("entry_price"), "stop": r.get("stop_price"),
                                    "risk_pct": r.get("risk_pct"), "close": r.get("close")},
                        source="strategy",
                        run_id=run_key,
                        reason="；".join(reasons)[:400],
                        confidence=_clamp(r.get("score")),
                        refs=[{"table": table, "row_id": r.get("id"), "label": label}],
                    )
                    out[key]["new"] += 1
                except Exception as exc:  # noqa: BLE001
                    out["errors"].append("%s %s 写入失败：%s" % (table, code, str(exc)[:80]))
    finally:
        if own:
            db.close()
    return out


def append_picks_today() -> dict:
    """给晚间 job 用的零参入口（取当天）。"""
    today = dt.date.today().isoformat()
    try:
        r = append_picks_for(today)
        logger.info("决策桥：%s ⇒ 尾盘宝 新 %d/跳 %d ｜ 早盘宝 新 %d/跳 %d ｜ 错误 %d",
                    today, r["tail"]["new"], r["tail"]["skip"],
                    r["morning"]["new"], r["morning"]["skip"], len(r["errors"]))
        for e in r["errors"][:5]:
            logger.warning("决策桥：%s", e)
        return r
    except Exception as exc:  # noqa: BLE001
        logger.warning("决策桥失败（不影响主流程）：%s", str(exc)[:160])
        return {"tail": {"new": 0, "skip": 0}, "morning": {"new": 0, "skip": 0}, "errors": [str(exc)[:160]]}
