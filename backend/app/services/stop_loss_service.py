"""止损纪律执行化：把选股结果里的止损位自动转成预警规则 + 吊灯移动止损（D8④，2026-08-30）。

顶尖投资者铁律：买入前先定止损，跌破即执行。这里把"文字提示"升级为"自动预警"——
选股结果带 stop 价位的股票，自动创建一条"跌破止损价"预警规则，由预警扫描（盘中任务）持续监测。

移动止损（Chandelier Exit，D8④）：止损价 = 期间最高价 − 3×ATR(22)，只上移不下移——
初始止损防深套，吊灯上移防"坐电梯"。update_trailing_stops() 由预警扫描每次扫描前调用。

幂等：同一股票+同一交易日只建一条止损规则，避免重复。
"""
import datetime as dt
import json
import threading

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRule

logger = get_logger("stop_loss", "calc")

STOP_RULE_PREFIX = "止损"


def chandelier_stop(klines: list) -> float | None:
    """吊灯止损价（纯函数，可单测）：HH(22) − 3×ATR(22)。

    klines: 升序 K 线对象列表（需 high/low/close 属性）；不足 23 根返回 None。
    ATR 用真实波幅 TR = max(h−l, |h−prev_c|, |l−prev_c|) 的 22 日简单均值。
    """
    if not klines or len(klines) < 23:
        return None
    highs = [k.high for k in klines[-22:] if k.high is not None]
    if not highs:
        return None  # Claude 审查 #2：high 全 None 时 max() 会抛 ValueError，须兜底
    hh = max(highs)
    trs = []
    for i in range(len(klines) - 22, len(klines)):
        h = klines[i].high
        l = klines[i].low
        prev_c = klines[i - 1].close if i > 0 else None
        if h is None or l is None:
            continue
        tr = h - l
        if prev_c is not None:
            tr = max(tr, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    if not trs or hh is None:
        return None
    atr = sum(trs) / len(trs)
    return round(hh - 3 * atr, 2)


def update_trailing_stops() -> int:
    """吊灯移动止损更新：对带 trail_type=chandelier 的止损规则，按最新 K 线重算
    HH(22)−3×ATR(22)，只上移不下移。返回更新条数。"""
    from app.models.kline import KlineDaily

    db = SessionLocal()
    updated = 0
    try:
        rules = db.execute(
            select(AlertRule).where(
                AlertRule.cond_type == "price",
                AlertRule.enabled == 1,
            )
        ).scalars().all()
        for r in rules:
            try:
                params = json.loads(r.params_json or "{}")
            except Exception:  # noqa: BLE001
                continue
            if params.get("trail_type") != "chandelier":
                continue
            krows = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == r.ts_code)
                    .order_by(KlineDaily.trade_date.desc())
                    .limit(30)
                )
                .scalars()
                .all()
            )
            if not krows:
                continue
            trail = chandelier_stop(list(reversed(krows)))
            if trail is None:
                continue
            cur = params.get("value")
            base = params.get("stop_base", cur)
            if isinstance(cur, (int, float)) and trail > cur:
                # 只上移不下移；不低于初始止损（base）
                new_val = round(max(trail, base if isinstance(base, (int, float)) else trail), 2)
                if new_val != cur:
                    params["value"] = new_val
                    r.params_json = json.dumps(params, ensure_ascii=False)
                    updated += 1
                    logger.info("吊灯止损上移 #%d %s: %s → %s", r.id, r.name, cur, new_val)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("吊灯移动止损更新失败: %s", exc)
        db.rollback()
    finally:
        db.close()
    return updated


def _rule_exists(db, ts_code: str, trade_date: str) -> bool:
    """是否已为该股票当日建过止损规则。"""
    import json

    rules = db.execute(
        select(AlertRule).where(AlertRule.ts_code == ts_code, AlertRule.cond_type == "price")
    ).scalars().all()
    for r in rules:
        try:
            params = json.loads(r.params_json or "{}")
        except Exception:  # noqa: BLE001
            continue
        if params.get("source") == "stop_loss" and params.get("date") == trade_date:
            return True
    return False


def auto_create_stop_rules(results: list[dict], source: str = "tail", trail_type: str | None = None) -> int:
    """为选股结果自动创建止损预警规则。

    results: [{symbol, ts_code, name, stop, ...}]（stop 为止损价，None 则跳过）
    source: 选股来源（tail/morning，用于命名）
    trail_type: "chandelier" 时启用吊灯移动止损（D8④：HH(22)−3×ATR(22) 只上移不下移），
                默认 None = 静态止损（向后兼容）
    返回创建的规则数。
    进程内互斥：9:25-9:45 窗口 API 与调度可能并发调用，"检查-插入"竞态会建重复规则。
    """
    if not results:
        return 0

    with _STOP_RULE_LOCK:
        return _auto_create_stop_rules_locked(results, source, trail_type)


_STOP_RULE_LOCK = threading.Lock()


def _auto_create_stop_rules_locked(results: list[dict], source: str, trail_type: str | None = None) -> int:
    """为选股结果自动创建止损预警规则（带可选的吊灯移动止损）。"""
    if not results:
        return 0
    today = dt.date.today().isoformat()
    db = SessionLocal()
    created = 0
    try:
        for r in results:
            stop = r.get("stop")
            if not stop or stop <= 0:
                continue
            ts_code = r.get("ts_code") or ""
            symbol = r.get("symbol") or ts_code.split(".")[0]
            name = r.get("name") or ""
            if not ts_code:
                continue
            if _rule_exists(db, ts_code, today):
                continue
            params = {"op": "lt", "value": stop, "source": "stop_loss", "date": today}
            if trail_type:
                params["trail_type"] = trail_type
                params["stop_base"] = stop  # 初始止损=移动止损的下限
            rule = AlertRule(
                ts_code=ts_code,
                symbol=symbol,
                name=f"{STOP_RULE_PREFIX} {name}",
                cond_type="price",
                params_json=json.dumps(params, ensure_ascii=False),
                channels_json='["inapp"]',
                cooldown_minutes=60,
                created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
            db.add(rule)
            created += 1
        db.commit()
        if created:
            logger.info("止损纪律：为 %d 只股票自动创建跌破止损预警规则", created)
        return created
    except Exception as exc:  # noqa: BLE001
        logger.warning("止损规则自动创建失败: %s", exc)
        return 0
    finally:
        db.close()
