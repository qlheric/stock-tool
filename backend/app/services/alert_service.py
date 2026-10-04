"""预警服务：规则 CRUD + 触发判定 + 冷却 + 推送。"""
import datetime as dt
import json

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRecord, AlertRule
from app.models.fundflow import BigDeal
from app.services.big_deal_guard import filter_big_deals
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.services.indicator_service import get_indicator_series

logger = get_logger("alert_service", "data")

COOLDOWN_MINUTES = 30


# ---------------- CRUD ----------------

def create_rule(
    ts_code: str, symbol: str, name: str, cond_type: str,
    params: dict, channels: list[str] | None = None,
    cooldown_minutes: int = COOLDOWN_MINUTES,
) -> AlertRule:
    db = SessionLocal()
    try:
        rule = AlertRule(
            ts_code=ts_code,
            symbol=symbol,
            name=name,
            cond_type=cond_type,
            params_json=json.dumps(params, ensure_ascii=False),
            channels_json=json.dumps(channels or ["inapp"], ensure_ascii=False),
            cooldown_minutes=cooldown_minutes,
            created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        db.add(rule)
        db.commit()
        db.refresh(rule)
        logger.info("创建预警规则 #%d: %s %s", rule.id, name, ts_code)
        return rule
    finally:
        db.close()


def list_rules(enabled_only: bool = False) -> list[dict]:
    db = SessionLocal()
    try:
        q = db.query(AlertRule)
        if enabled_only:
            q = q.filter(AlertRule.enabled == 1)
        rules = q.order_by(AlertRule.id.desc()).all()
        return [_rule_to_dict(r) for r in rules]
    finally:
        db.close()


def get_rule(rule_id: int) -> dict | None:
    db = SessionLocal()
    try:
        r = db.get(AlertRule, rule_id)
        return _rule_to_dict(r) if r else None
    finally:
        db.close()


def update_rule(rule_id: int, **fields) -> dict | None:
    db = SessionLocal()
    try:
        r = db.get(AlertRule, rule_id)
        if r is None:
            return None
        for k, v in fields.items():
            if k in ("params",):
                setattr(r, "params_json", json.dumps(v, ensure_ascii=False))
            elif k in ("channels",):
                setattr(r, "channels_json", json.dumps(v, ensure_ascii=False))
            elif hasattr(r, k):
                setattr(r, k, v)
        db.commit()
        db.refresh(r)
        return _rule_to_dict(r)
    finally:
        db.close()


def delete_rule(rule_id: int) -> bool:
    db = SessionLocal()
    try:
        r = db.get(AlertRule, rule_id)
        if r is None:
            return False
        db.delete(r)
        db.commit()
        return True
    finally:
        db.close()


def _rule_to_dict(r: AlertRule) -> dict:
    return {
        "id": r.id,
        "ts_code": r.ts_code,
        "symbol": r.symbol,
        "name": r.name,
        "cond_type": r.cond_type,
        "params": json.loads(r.params_json or "{}"),
        "channels": json.loads(r.channels_json or '["inapp"]'),
        "cooldown_minutes": r.cooldown_minutes,
        "enabled": bool(r.enabled),
        "created_at": r.created_at,
        "last_triggered_at": r.last_triggered_at,
    }


# ---------------- 触发判定 ----------------

def check_alerts() -> dict:
    """扫描全部启用规则并判定触发。返回触发数量。

    扫描前先做吊灯移动止损更新（D8④：HH(22)−3×ATR(22) 只上移不下移，
    防坐电梯；更新失败不影响正常预警扫描）。
    """
    try:
        from app.services.stop_loss_service import update_trailing_stops

        n_up = update_trailing_stops()
        if n_up:
            logger.info("吊灯移动止损更新 %d 条", n_up)
    except Exception as exc:  # noqa: BLE001
        logger.warning("移动止损更新失败（跳过）: %s", exc)

    rules = list_rules(enabled_only=True)
    now = dt.datetime.now()
    triggered = 0
    for r in rules:
        try:
            if _check_single(r, now):
                triggered += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("规则 #%d 判定异常: %s", r["id"], exc)
    logger.info("预警扫描完成：%d 条规则，触发 %d 条", len(rules), triggered)
    return {"checked": len(rules), "triggered": triggered}


def _check_single(rule: dict, now: dt.datetime) -> bool:
    """单条规则判定。命中则记录并推送，返回是否触发。"""
    # 冷却检查
    last = rule.get("last_triggered_at") or ""
    if last:
        last_dt = dt.datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
        if (now - last_dt).total_seconds() < rule["cooldown_minutes"] * 60:
            return False

    hit, content = _evaluate_rule(rule)
    if not hit:
        return False

    # 记录触发
    db = SessionLocal()
    try:
        db.add(
            AlertRecord(
                rule_id=rule["id"],
                ts_code=rule["ts_code"],
                content=content,
                triggered_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            )
        )
        db_rule = db.get(AlertRule, rule["id"])
        db_rule.last_triggered_at = now.strftime("%Y-%m-%d %H:%M:%S")
        db.commit()
    finally:
        db.close()

    _push(rule, content, now)
    logger.info("触发预警 #%d %s: %s", rule["id"], rule["name"], content)
    return True


def get_price_for_alert(ts_code: str, db=None) -> dict:
    """价格类规则取数：**实时优先 · 降级带标注**。

    返回 ``{"price": float|None, "price_source": "realtime"|"daily_kline"|None, "price_ts": str|None}``。
    ``price_source`` / ``price_ts`` 两字段供前端显示「数据时点」（前端侧见派单 `20261002-2221` §二.4）。

    与 `realtime_alert_service` 的关系（§二.3 落注释）：二者是**两条并列路径、互不覆盖** ——
    后者盯「白名单（止损/持仓）秒级止损」；本函数服务 `AlertRule` 的**价格类**规则。
    本次修复把 `AlertRule` 价格类规则接进实时链（此前它只读日K ⇒ 不在实时链覆盖内）。
    """
    symbol = ts_code.split(".")[0]
    # 1) 实时（腾讯 qt 秒级源；与 realtime_alert_service 用同一适配器）
    try:
        from app.collectors.tencent_quote_adapter import TencentQuoteAdapter

        quotes = TencentQuoteAdapter().get_quotes([symbol])
        if quotes:
            q = quotes[0]
            if q.get("close") is not None:
                return {"price": float(q["close"]), "price_source": "realtime",
                        "price_ts": str(q.get("time") or "")}
    except Exception as exc:  # noqa: BLE001  实时源是旁路：失败即降级，不得打挂判定
        logger.warning("实时价拉取失败，降级日K：%s %s", ts_code, exc)

    # 2) 降级：日K 最新收盘（**必须带标注**，禁静默当实时价）
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        k = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
            )
            .scalars()
            .first()
        )
        if k and k.close is not None:
            return {"price": float(k.close), "price_source": "daily_kline",
                    "price_ts": str(k.trade_date)}
    finally:
        if own_db:
            db.close()
    return {"price": None, "price_source": None, "price_ts": None}


def _evaluate_rule(rule: dict) -> tuple[bool, str]:
    """按条件类型评估规则。返回 (是否命中, 内容)。"""
    ts_code = rule["ts_code"]
    params = rule["params"]
    db = SessionLocal()
    try:
        if rule["cond_type"] == "price":
            # 价格类规则：**实时价优先**，取不到回落日K并**显式标注来源**
            # （2026-10-04 r513 · 派单 20261002-2221：原实现只读 KlineDaily.close ⇒ 盘中判的是
            #  上一交易日收盘价 = 「盘后信号 + 盘中空扫」、止损晚一步。资金/指标类判据一律不动。）
            pr = get_price_for_alert(ts_code, db=db)
            price = pr["price"]
            if price is None:
                return False, ""
            op = params.get("op", "gt")
            value = params.get("value", 0)
            # 来源标注：实时带时刻；日K 显式标「降级」⇒ 前端/日志一眼可辨数据时点
            tag = (f"实时 {pr['price_ts']}" if pr["price_source"] == "realtime"
                   else f"日K {pr['price_ts']}·降级")
            if (op == "gt" and price > value) or (op == "lt" and price < value):
                return True, f"{rule['symbol']} 价格 {price:.2f} {'突破' if op == 'gt' else '跌破'} {value}（{tag}）"
            return False, ""

        if rule["cond_type"] == "indicator":
            ind = params.get("ind", "")
            series = get_indicator_series(ts_code, limit=5)
            if not series or len(series) < 2:
                return False, ""
            latest, prev = series[-1], series[-2]
            symbol = rule["symbol"]
            if ind == "macd_golden" and latest["macd_dif"] and latest["macd_dea"] and prev["macd_dif"] and prev["macd_dea"]:
                if prev["macd_dif"] <= prev["macd_dea"] and latest["macd_dif"] > latest["macd_dea"]:
                    return True, f"{symbol} MACD金叉（{latest['trade_date']}）"
            if ind == "kdj_golden" and latest["kdj_k"] and latest["kdj_d"] and prev["kdj_k"] and prev["kdj_d"]:
                if prev["kdj_k"] <= prev["kdj_d"] and latest["kdj_k"] > latest["kdj_d"]:
                    return True, f"{symbol} KDJ金叉（{latest['trade_date']}）"
            if ind == "rsi_oversold" and latest["rsi14"] is not None:
                if latest["rsi14"] < 30:
                    return True, f"{symbol} RSI超卖 {latest['rsi14']:.1f}（{latest['trade_date']}）"
            if ind == "rsi_overbought" and latest["rsi14"] is not None:
                if latest["rsi14"] > 70:
                    return True, f"{symbol} RSI超买 {latest['rsi14']:.1f}（{latest['trade_date']}）"
            if ind == "volume_surge" and latest["vol_ratio"] is not None:
                if latest["vol_ratio"] >= 2:
                    return True, f"{symbol} 放量 量比{latest['vol_ratio']:.1f}（{latest['trade_date']}）"
            return False, ""

        if rule["cond_type"] == "fund":
            ftype = params.get("type", "big_deal_buy")
            # 读取守卫：丢掉跨页「整段复现」的重复行（存量跨页重复 16036 行；写入侧已修）
            deals = filter_big_deals(
                db,
                db.execute(
                    select(BigDeal)
                    .where(BigDeal.symbol == rule["symbol"])
                    .order_by(BigDeal.trade_time.desc())
                    .limit(20)
                )
                .scalars()
                .all(),
            )
            if not deals:
                return False, ""
            if ftype == "big_deal_buy":
                buy_amt = sum(d.amount or 0 for d in deals if "买" in (d.deal_type or ""))
                if buy_amt > 0:
                    return True, f"{rule['symbol']} 大单买入 {buy_amt/1e8:.2f}亿"
            elif ftype == "big_deal_sell":
                sell_amt = sum(d.amount or 0 for d in deals if "卖" in (d.deal_type or ""))
                if sell_amt > 0:
                    return True, f"{rule['symbol']} 大单卖出 {sell_amt/1e8:.2f}亿"
            return False, ""
        return False, ""
    finally:
        db.close()


# ---------------- 推送 ----------------

def _push(rule: dict, content: str, now: dt.datetime) -> None:
    """推送预警。通道：站内（记录已写）+ 邮件 + 企业微信。"""
    channels = rule.get("channels") or ["inapp"]
    for ch in channels:
        if ch == "email":
            try:
                _send_email(rule, content)
            except Exception as exc:  # noqa: BLE001
                logger.warning("邮件推送失败: %s", exc)
        elif ch == "wecom":
            try:
                _send_wecom(rule, content)
            except Exception as exc:  # noqa: BLE001
                logger.warning("企业微信推送失败: %s", exc)
        # inapp：触发记录已写入，前端查询展示


def _send_wecom(rule: dict, content: str) -> None:
    """企业微信群机器人推送（Webhook）。"""
    import requests

    from app.core.config import settings

    if not settings.wecom_webhook:
        logger.info("企业微信 Webhook 未配置，跳过推送")
        return
    payload = {"msgtype": "text", "text": {"content": f"【股票预警】{rule['name']}\n{content}"}}
    resp = requests.post(settings.wecom_webhook, json=payload, timeout=10)
    resp.raise_for_status()


def _send_email(rule: dict, content: str) -> None:
    """邮件推送（预留，需配置 SMTP 后启用）。"""
    from app.core.config import settings

    if not settings.smtp_host:
        logger.info("SMTP 未配置，跳过邮件推送")
        return
    import smtplib
    from email.mime.text import MIMEText

    msg = MIMEText(content, "plain", "utf-8")
    msg["Subject"] = f"[股票预警] {rule['name']}"
    msg["From"] = settings.smtp_user
    msg["To"] = settings.alert_email
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        server.starttls()
        server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)


# ---------------- 触发记录 ----------------

def list_records(limit: int = 50) -> list[dict]:
    db = SessionLocal()
    try:
        rows = db.query(AlertRecord).order_by(AlertRecord.triggered_at.desc()).limit(limit).all()
        return [
            {
                "id": r.id,
                "rule_id": r.rule_id,
                "ts_code": r.ts_code,
                "content": r.content,
                "triggered_at": r.triggered_at,
                "status": r.status,
            }
            for r in rows
        ]
    finally:
        db.close()
