"""持仓卖出信号服务：趋势破坏 / 移动止损 / 情绪退潮 / 临近止盈。

纯函数 calc_position_signals 负责把每只持仓的行情快照转成结构化卖出信号（不连库），
DB 函数 get_position_sell_signals 负责从库里组装行情快照并调用纯函数，
push_position_signals 把 danger 级信号写入站内预警 AlertRecord。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRecord
from app.models.emotion import EmotionDaily
from app.models.kline import KlineDaily
from app.models.sim import SimPosition

logger = get_logger("position_signal", "calc")

# 信号级别优先级（danger 最高），用于去重与排序
_LEVEL_RANK = {"danger": 0, "warn": 1, "info": 2}


def _num(row: dict, key: str):
    """安全取数值字段：非 int/float 一律视为缺失，避免脏数据触发规则。"""
    value = row.get(key)
    return value if isinstance(value, (int, float)) else None


def calc_position_signals(rows: list[dict], emotion_phase: str = "") -> list[dict]:
    """把每只持仓的行情快照转成卖出信号列表（纯函数，不连库）。

    rows 每个元素字段：symbol/name/buy_price/stop_price/close/ma20/high_since_buy，
    可选 target（临近止盈用）。缺字段的持仓跳过对应规则；空 rows 返回 []。
    信号按 (symbol, signal_type) 去重，同类型取更高级别，输出按 danger>warn>info 排序。
    """
    if not rows:
        return []

    dedup: dict[tuple[str, str], dict] = {}
    for row in rows:
        symbol = row.get("symbol") or ""
        name = row.get("name") or symbol
        close = _num(row, "close")
        buy_price = _num(row, "buy_price")
        stop_price = _num(row, "stop_price")
        ma20 = _num(row, "ma20")
        high_since_buy = _num(row, "high_since_buy")
        target = _num(row, "target")

        signals: list[dict] = []

        # 1. 趋势破坏：收盘跌破 20 日均线（danger）
        if close is not None and ma20 is not None and close < ma20:
            signals.append({
                "symbol": symbol, "name": name, "signal_type": "trend_break",
                "label": "趋势破坏",
                "detail": f"{name} 收盘 {close:.2f} 跌破20日均线 {ma20:.2f}",
                "level": "danger",
            })

        # 2. 移动止损：自持仓最高收盘回撤 ≥10%（danger）
        if high_since_buy is not None and high_since_buy > 0 and close is not None \
                and (close - high_since_buy) / high_since_buy * 100 <= -10:
            signals.append({
                "symbol": symbol, "name": name, "signal_type": "trailing_stop",
                "label": "移动止损",
                "detail": f"{name} 自最高 {high_since_buy:.2f} 回撤至 {close:.2f}（≥10%）",
                "level": "danger",
            })

        # 3. 跌破止损价（danger）
        if close is not None and stop_price is not None and close <= stop_price:
            signals.append({
                "symbol": symbol, "name": name, "signal_type": "stop_hit",
                "label": "跌破止损价",
                "detail": f"{name} 收盘 {close:.2f} 跌破止损价 {stop_price:.2f}",
                "level": "danger",
            })

        # 4. 情绪退潮且浮亏（warn）
        if emotion_phase in ("退潮", "冰点") and close is not None \
                and buy_price is not None and close < buy_price:
            signals.append({
                "symbol": symbol, "name": name, "signal_type": "emotion_ebb",
                "label": "情绪退潮",
                "detail": f"{name} 情绪{emotion_phase}，收盘 {close:.2f} 低于成本 {buy_price:.2f}",
                "level": "warn",
            })

        # 5. 临近止盈：距目标价 ≤3%（info），无 target 字段则跳过
        if target is not None and close is not None and close > 0 \
                and (target - close) / close * 100 <= 3:
            signals.append({
                "symbol": symbol, "name": name, "signal_type": "near_target",
                "label": "临近止盈",
                "detail": f"{name} 距目标价 {target:.2f} 不足3%（现价 {close:.2f}）",
                "level": "info",
            })

        for sig in signals:
            key = (sig["symbol"], sig["signal_type"])
            # 同 (symbol, signal_type) 去重：保留更高级别
            if key not in dedup or _LEVEL_RANK.get(sig["level"], 9) < _LEVEL_RANK.get(dedup[key]["level"], 9):
                dedup[key] = sig

    result = list(dedup.values())
    result.sort(key=lambda s: (_LEVEL_RANK.get(s["level"], 9), s["symbol"], s["signal_type"]))
    return result


def _latest_emotion_phase(db) -> str:
    """取 EmotionDaily 最新一条的情绪周期结论，失败返回空串。"""
    try:
        phase = db.execute(
            select(EmotionDaily.emotion_phase)
            .order_by(EmotionDaily.trade_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        return phase or ""
    except Exception:  # noqa: BLE001
        return ""


def get_position_sell_signals() -> dict:
    """为所有 open 持仓（模拟盘 + 真实持仓）生成卖出信号（全 try/except 容错）。

    每只持仓取 KlineDaily 最近 40 条（降序）：latest close、MA20（最新20条均值）、
    high_since_buy（近40条最高收盘）；情绪取 EmotionDaily 最新一条。
    真实持仓用 avg_cost 作买入价、手动 stop_price（可选）。
    """
    db = SessionLocal()
    try:
        positions: list[dict] = []
        # 模拟盘持仓
        sim_positions = db.query(SimPosition).filter(SimPosition.status == "open").all()
        for pos in sim_positions:
            positions.append(
                {
                    "source": "模拟盘",
                    "ts_code": pos.ts_code,
                    "symbol": pos.symbol,
                    "name": pos.name,
                    "buy_price": pos.buy_price,
                    "stop_price": pos.stop_price,
                }
            )
        # 真实持仓（手动录入）
        try:
            from app.models.real_position import RealPosition

            real_positions = db.query(RealPosition).filter(RealPosition.status == "open").all()
            for pos in real_positions:
                positions.append(
                    {
                        "source": "真实持仓",
                        "ts_code": pos.ts_code,
                        "symbol": pos.symbol,
                        "name": pos.name,
                        "buy_price": pos.avg_cost,
                        "stop_price": pos.stop_price,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("真实持仓读取失败: %s", exc)

        emotion_phase = _latest_emotion_phase(db)
        rows: list[dict] = []
        for p in positions:
            try:
                krows = (
                    db.query(KlineDaily)
                    .filter(KlineDaily.ts_code == p["ts_code"])
                    .order_by(KlineDaily.trade_date.desc())
                    .limit(40)
                    .all()
                )
                if not krows:
                    continue
                closes = [k.close for k in krows if k.close is not None]
                if not closes:
                    continue
                ma20 = sum(closes[:20]) / len(closes[:20])
                rows.append({
                    "symbol": p["symbol"],
                    "name": p["name"],
                    "buy_price": p["buy_price"],
                    "stop_price": p["stop_price"],
                    "close": closes[0],
                    "ma20": ma20,
                    "high_since_buy": max(closes),
                })
            except Exception as exc:  # noqa: BLE001
                logger.warning("组装持仓行情失败 %s: %s", p.get("symbol"), exc)
                continue

        signals = calc_position_signals(rows, emotion_phase)
        return {"signals": signals, "checked": len(rows), "emotion_phase": emotion_phase}
    except Exception as exc:  # noqa: BLE001
        logger.warning("生成持仓卖出信号失败: %s", exc)
        return {"signals": [], "checked": 0, "emotion_phase": ""}
    finally:
        db.close()


def push_position_signals(force: bool = False) -> dict:
    """把 danger 级卖出信号写入站内预警 AlertRecord + 多渠道推送（企业微信+个人微信）。

    同一 symbol 当日已写过 [卖出信号] 前缀则跳过（force=True 忽略去重）。
    返回 {"pushed": n, "signals": [...]}。
    """
    data = get_position_sell_signals()
    signals = data.get("signals", [])
    danger_signals = [s for s in signals if s.get("level") == "danger"]
    if not danger_signals:
        return {"pushed": 0, "signals": signals}

    db = SessionLocal()
    try:
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        today = now[:10]
        pushed = 0
        for sig in danger_signals:
            symbol = sig.get("symbol") or ""
            if not force:
                exists = (
                    db.query(AlertRecord)
                    .filter(
                        AlertRecord.ts_code == symbol,
                        AlertRecord.content.like("[卖出信号]%"),
                        AlertRecord.triggered_at.like(f"{today}%"),
                    )
                    .first()
                )
                if exists:
                    continue
            db.add(
                AlertRecord(
                    rule_id=0,  # 系统级信号，无对应预警规则
                    ts_code=symbol,
                    content=f"[卖出信号]{sig.get('label')}：{sig.get('detail')}",
                    triggered_at=now,
                    status="created",
                )
            )
            pushed += 1
        db.commit()
        # 多渠道实时提醒（持仓操作：跌破止损/趋势破坏等 danger 信号）
        # ⚠ 仅当有新信号写入（pushed>0）时才推送，避免盘中每 10 分钟重复刷屏
        if pushed > 0:
            try:
                from app.services.push_service import push_message

                shown = danger_signals[:5]
                lines = ["🔴 持仓操作提醒（盘中实时）："]
                for sig in shown:
                    op = {
                        "stop_hit": "立即止损离场",
                        "trend_break": "减仓/止损",
                        "trailing_stop": "执行移动止损",
                        "emotion_ebb": "减仓避险",
                    }.get(sig.get("signal_type"), "按纪律操作")
                    lines.append(f"• {sig.get('name')}（{sig.get('symbol')}）")
                    lines.append(f"    {sig.get('label')}：{sig.get('detail')} → {op}")
                lines.append("")
                lines.append("少亏优先：破位不犹豫，反弹不恋战。")
                # 2026-10-02 派单 §A3：标题固定 + 内容随标的变 ⇒ 按**标的**分去重键，
                # 否则当天换一只票触发的真实卖出信号会被「同日+标题」误判重复而漏推。
                push_message("持仓卖出信号", "\n".join(lines),
                             dedup_suffix="+".join(sorted(str(s.get("symbol")) for s in shown)))
            except Exception as exc:  # noqa: BLE001
                logger.warning("持仓信号多渠道推送失败: %s", exc)
        return {"pushed": pushed, "signals": signals}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("写入卖出信号预警失败: %s", exc)
        return {"pushed": 0, "signals": signals}
    finally:
        db.close()
