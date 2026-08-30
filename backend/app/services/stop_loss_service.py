"""止损纪律执行化：把选股结果里的止损位自动转成预警规则。

顶尖投资者铁律：买入前先定止损，跌破即执行。这里把"文字提示"升级为"自动预警"——
选股结果带 stop 价位的股票，自动创建一条"跌破止损价"预警规则，由预警扫描（盘中任务）持续监测。

幂等：同一股票+同一交易日只建一条止损规则，避免重复。
"""
import datetime as dt
import threading

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRule

logger = get_logger("stop_loss", "calc")

STOP_RULE_PREFIX = "止损"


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


def auto_create_stop_rules(results: list[dict], source: str = "tail") -> int:
    """为选股结果自动创建止损预警规则。

    results: [{symbol, ts_code, name, stop, ...}]（stop 为止损价，None 则跳过）
    source: 选股来源（tail/morning，用于命名）
    返回创建的规则数。
    进程内互斥：9:25-9:45 窗口 API 与调度可能并发调用，"检查-插入"竞态会建重复规则。
    """
    if not results:
        return 0

    with _STOP_RULE_LOCK:
        return _auto_create_stop_rules_locked(results, source)


_STOP_RULE_LOCK = threading.Lock()


def _auto_create_stop_rules_locked(results: list[dict], source: str) -> int:
    """为选股结果自动创建止损预警规则。

    results: [{symbol, ts_code, name, stop, ...}]（stop 为止损价，None 则跳过）
    source: 选股来源（tail/morning，用于命名）
    返回创建的规则数。
    """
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
            rule = AlertRule(
                ts_code=ts_code,
                symbol=symbol,
                name=f"{STOP_RULE_PREFIX} {name}",
                cond_type="price",
                params_json=f'{{"op": "lt", "value": {stop}, "source": "stop_loss", "date": "{today}"}}',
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
