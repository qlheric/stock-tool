"""明日关注服务：多源组合生成次日观察候选，随每日复盘更新，参与自我进化。

设计（宁缺毋滥 + 宽覆盖）：
- 候选来源 4 组：
  ① 趋势组（breakout 强势突破 / pullback 回踩低吸 / trend_follow 趋势跟随）
  ② 反转组（bottom_reversal 底部反转 / oversold_bounce 超跌反弹）
  ③ 动能组（当日涨停梯队 / 当日放量强势股）
- 打分：策略 refine_score 为基础，涨停/放量加成，按关注分排序取 TOP N
- 落库：watch_pick 表（每日复盘时生成，watch_date=复盘日），供回填与进化
- 回填：次日/3日/5日涨跌（T+1 起算）
- 进化：进 strategy_evolution（strategy_type=watch_xxx），随每日策略自我进化回填胜率

数据源保护：复盘仅在收盘后（15:00）生成；盘中返回 is_ready=false。
"""
import datetime as dt
import json

from sqlalchemy import or_, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.forward_return import forward_return_pct

logger = get_logger("watch", "calc")

# 趋势组策略（收盘后扫描，K 线已定，公平）
# 🔴 不再硬编码 horizon（2026-09-13 减法专项）：周期一律由 `_watch_horizon()` 问真源，
#    原先第 4 位是字面量，构成**第二份口径表** —— 实测 `momentum_strong` 自报 `short`、
#    真源为 `short_mid`，同一策略两个权威答案（库内 57 行）。
TREND_STRATEGIES = [
    ("breakout", "trend_breakout", "强势突破"),
    ("pullback", "trend_pullback", "回踩低吸"),
    ("trend_follow", "trend_follow", "趋势跟随"),
]
# 反转组策略
REVERSAL_STRATEGIES = [
    ("bottom_reversal", "reversal_bottom", "底部反转"),
    ("oversold_bounce", "reversal_oversold", "超跌反弹"),
]
TOP_N = 10  # 最终候选数


def _watch_horizon(source: str) -> str:
    """关注来源（裸名）→ 周期，**唯一真源派生**。

    `watch_pick.source` 存裸名（`momentum_limit`），真源键带 `watch_` 前缀；
    `trading_style.horizon_of()` 已做裸名归一（2026-09-13 加防），此处只负责拼前缀。
    """
    from app.services.trading_style import horizon_of

    return horizon_of(f"watch_{source}")
MAX_PER_SOURCE = 6  # 每组最多取 6（保证多源覆盖）


def build_tomorrow_watch(limit: int = TOP_N, date: str = "") -> dict:
    """生成明日关注（多源组合，收盘后运行；历史日期可补生成）。

    返回结构：
    - is_ready / reason / available_time
    - groups: [{source, label, horizon, items: [...]}]
    - items: 合并去重后的完整候选（按关注分排序）
    """
    from app.utils.trade_calendar import is_trade_day

    date = date or dt.date.today().isoformat()
    now = dt.datetime.now()
    today = dt.date.today().isoformat()
    # 非交易日（含历史周末）不生成；今日仅收盘后生成
    if not is_trade_day(date):
        return {"date": date, "is_ready": False, "reason": "非交易日", "available_time": "15:00",
                "groups": [], "items": []}
    if date == today and now.time() < dt.time(15, 0):
        return {"date": date, "is_ready": False, "reason": "尚未收盘", "available_time": "15:00",
                "groups": [], "items": []}

    from app.services.screener_service import run_screener

    seen: dict[str, dict] = {}
    groups: list[dict] = []

    # ① 趋势组
    for sid, src, label in TREND_STRATEGIES:
        try:
            horizon = _watch_horizon(src)
            r = run_screener(strategy_id=sid, limit=10)
            group_items = []
            for item in (r.get("results") or [])[:MAX_PER_SOURCE]:
                _add(seen, item, src, label, horizon)
                group_items.append(
                    {"symbol": item.get("symbol"), "name": item.get("name"),
                     "refine_score": item.get("refine_score"), "score": item.get("refine_score") or 0}
                )
            groups.append({"source": src, "label": label, "horizon": horizon, "items": group_items})
        except Exception as exc:  # noqa: BLE001
            logger.warning("明日关注-趋势 %s 失败: %s", sid, exc)

    # ② 反转组
    for sid, src, label in REVERSAL_STRATEGIES:
        try:
            horizon = _watch_horizon(src)
            r = run_screener(strategy_id=sid, limit=10)
            group_items = []
            for item in (r.get("results") or [])[:MAX_PER_SOURCE]:
                _add(seen, item, src, label, horizon)
                group_items.append(
                    {"symbol": item.get("symbol"), "name": item.get("name"),
                     "refine_score": item.get("refine_score"), "score": item.get("refine_score") or 0}
                )
            groups.append({"source": src, "label": label, "horizon": horizon, "items": group_items})
        except Exception as exc:  # noqa: BLE001
            logger.warning("明日关注-反转 %s 失败: %s", sid, exc)

    # ③ 动能组：当日涨停/放量强势（从当日 K 线）
    _add_momentum(seen, date)

    # 落库 + 回填 + 排序（进化权重：来源组映射中枢策略权重，强化>1 加分/淘汰剔除）
    items = list(seen.values())
    _apply_evolution_weights(items)
    items.sort(key=lambda x: -(x.get("score") or 0))
    items = items[:limit]
    _record_watch(items, date)
    _backfill_watch()

    return {
        "date": date,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "is_ready": True,
        "groups": groups,
        "items": items,
    }


def _apply_evolution_weights(items: list[dict]) -> None:
    """按来源组应用中枢进化权重（与选股器共用 get_strategy_weight）。

    来源 → 中枢策略类型映射：
    trend_breakout→screener_breakout, trend_pullback→screener_pullback,
    trend_follow→screener_trend_follow, reversal_bottom→screener_bottom_reversal,
    reversal_oversold→screener_oversold_bounce,
    momentum_limit/momentum_strong→watch_momentum_limit/strong（中枢按 watch_ 提炼）。
    淘汰（权重<0.5）的来源组直接剔除。
    """
    from app.services.master_strategy_service import get_strategy_weight
    from app.services.market_environment_service import get_market_environment

    env = "全部"
    try:
        env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        pass
    src_map = {
        "trend_breakout": "screener_breakout",
        "trend_pullback": "screener_pullback",
        "trend_follow": "screener_trend_follow",
        "reversal_bottom": "screener_bottom_reversal",
        "reversal_oversold": "screener_oversold_bounce",
        "momentum_limit": "watch_momentum_limit",
        "momentum_strong": "watch_momentum_strong",
    }
    weights = {}
    for src in src_map:
        w = get_strategy_weight(environment=env, strategy_type=src_map[src])
        weights[src] = w
    keep = []
    for it in items:
        w = weights.get(it.get("source"), 1.0)
        if w < 0.5:
            continue  # 淘汰来源剔除
        it["weight"] = w
        it["score"] = round((it.get("score") or 0) * w, 1)
        keep.append(it)
    items[:] = keep


def _add(seen: dict, item: dict, source: str, label: str, horizon: str) -> None:
    """合并候选（按 ts_code 去重，先到先得）。"""
    ts = item.get("ts_code") or item.get("symbol", "")
    if not ts:
        return
    if ts in seen:
        return
    seen[ts] = {
        "symbol": item.get("symbol", ts),
        "name": item.get("name", ""),
        "ts_code": ts,
        "source": source,
        "source_label": label,
        "horizon": horizon,
        "refine_score": item.get("refine_score"),
        "score": item.get("refine_score") or 0,
        "close": item.get("close"),
        "pct_chg": item.get("pct_chg"),
        "board": item.get("board", ""),
        "trend": item.get("trend_label", ""),
        "reasons": item.get("reasons", []),
    }


def _add_momentum(seen: dict, date: str) -> None:
    """动能组：当日涨停（涨跌≥9.5%/19.5%）+ 放量强势（涨幅≥5% 且量比≥2）。"""
    from app.models.kline import KlineDaily
    from app.models.stock import StockBasic

    db = SessionLocal()
    try:
        rows = db.execute(
            select(KlineDaily).where(KlineDaily.trade_date == date).order_by(KlineDaily.pct_chg.desc())
        ).scalars().all()
        stock_map = {r.ts_code: r for r in db.execute(select(StockBasic)).scalars().all()}
        hist_start = (dt.date.fromisoformat(date) - dt.timedelta(days=40)).isoformat()
        hist = db.execute(
            select(KlineDaily).where(KlineDaily.trade_date >= hist_start, KlineDaily.trade_date < date)
        ).scalars().all()
    finally:
        db.close()
    if not rows:
        return
    hist_by_code: dict[str, list] = {}
    for h in hist:
        hist_by_code.setdefault(h.ts_code, []).append(h)

    # 涨停梯队
    limit_cnt = 0
    for k in rows:
        if limit_cnt >= MAX_PER_SOURCE:
            break
        pct = k.pct_chg or 0
        code = k.ts_code.split(".")[0]
        thr = 19.5 if code.startswith(("300", "301", "688", "689")) else 9.5
        if pct < thr:
            continue
        stock = stock_map.get(k.ts_code)
        if stock and stock.name.startswith(("ST", "*ST", "退")):
            continue
        limit_cnt += 1
        _add(seen, {
                "ts_code": k.ts_code,
                "symbol": k.ts_code.split(".")[0],
                "name": (stock_map.get(k.ts_code).name if stock_map.get(k.ts_code) else "") or k.ts_code,
                "close": k.close,
                "pct_chg": pct,
                "refine_score": 60 + min(20, limit_cnt * 3),
                "board": "",
                "reasons": [f"当日涨停 {pct:+.1f}%（梯队观察）"],
            },
            "momentum_limit",
            "涨停梯队",
            _watch_horizon("momentum_limit"),
        )
    # 放量强势（非涨停，涨幅 5-9.5%，量比≥2）
    strong_cnt = 0
    for k in rows:
        if strong_cnt >= MAX_PER_SOURCE:
            break
        pct = k.pct_chg or 0
        code = k.ts_code.split(".")[0]
        thr = 19.5 if code.startswith(("300", "301", "688", "689")) else 9.5
        if not (5 <= pct < thr):
            continue
        h = hist_by_code.get(k.ts_code, [])
        if len(h) < 6:
            continue
        vols = [x.vol for x in h[-5:] if x.vol]
        if not vols or sum(vols) == 0:
            continue
        avg5 = sum(vols) / len(vols)
        if avg5 <= 0 or (k.vol or 0) / avg5 < 2:
            continue
        stock = stock_map.get(k.ts_code)
        if stock and stock.name.startswith(("ST", "*ST", "退")):
            continue
        strong_cnt += 1
        _add(seen, {
                "ts_code": k.ts_code,
                "symbol": k.ts_code.split(".")[0],
                "name": (stock_map.get(k.ts_code).name if stock_map.get(k.ts_code) else "") or k.ts_code,
                "close": k.close,
                "pct_chg": pct,
                "refine_score": 55 + min(15, strong_cnt * 2),
                "board": "",
                "reasons": [f"放量强势 {pct:+.1f}% 量比{(k.vol or 0) / avg5:.1f}"],
            },
            "momentum_strong",
            "放量强势",
            _watch_horizon("momentum_strong"),
        )


def _record_watch(items: list[dict], date: str) -> None:
    """落库 watch_pick（幂等）。"""
    from app.models.watch_pick import WatchPick

    if not items:
        return
    db = SessionLocal()
    try:
        for it in items:
            exists = db.execute(
                select(WatchPick).where(
                    WatchPick.watch_date == date,
                    WatchPick.ts_code == it["ts_code"],
                    WatchPick.source == it["source"],
                )
            ).scalar_one_or_none()
            if exists:
                continue
            db.add(
                WatchPick(
                    watch_date=date,
                    ts_code=it["ts_code"],
                    symbol=it["symbol"],
                    name=it["name"],
                    source=it["source"],
                    score=it.get("score"),
                    refine_score=it.get("refine_score"),
                    close=it.get("close"),
                    pct_chg=it.get("pct_chg"),
                    reasons=json.dumps(it.get("reasons", []), ensure_ascii=False),
                    board=it.get("board", ""),
                    horizon=it.get("horizon", ""),
                )
            )
        db.commit()
        logger.info("明日关注落库 %d 条（%s）", len(items), date)
    except Exception as exc:  # noqa: BLE001
        logger.warning("明日关注落库失败: %s", exc)
    finally:
        db.close()


def _backfill_watch() -> None:
    """回填明日关注的次日/3日/5日涨跌（T+1 起算，幂等）。"""
    from app.models.kline import KlineDaily
    from app.models.watch_pick import WatchPick

    db = SessionLocal()
    try:
        rows = db.execute(
            select(WatchPick).where(or_(WatchPick.pct_1d.is_(None), WatchPick.pct_3d.is_(None), WatchPick.pct_5d.is_(None))).order_by(WatchPick.watch_date.asc())
        ).scalars().all()
        if not rows:
            return
        today = dt.date.today().isoformat()
        updated = 0
        for p in rows:
            if p.watch_date >= today:
                continue
            krows = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == p.ts_code, KlineDaily.trade_date > p.watch_date)
                    .order_by(KlineDaily.trade_date.asc())
                    .limit(10)
                )
                .scalars()
                .all()
            )
            if not krows:
                continue
            # ⚠️ 原 `base = p.close or krows[0].pre_close or 0` + `if base <= 0: continue`
            #    已于 2026-09-12 清除（派单 `20260912-1210` §二 死变量清理）：
            #    9-11 口径修正后 `pct_*` 改走 Π(1+pct_chg/100)、本函数又无 `max_5d` 块
            #    ⇒ `base` 唯一用途只剩那道跳过闸门，是**死变量**（且会误导后来者以为它承载基准语义）。
            #    实测：`watch_pick` 216 行中该闸门**触发 0 次**（197 放过 / 19 无 K 线）
            #    ⇒ 删除**行为零变化**。证据：`data/reports/b1_gray_20260912.json`。
            # 复权红线（9-11 决定 · 派单 2150）：前向收益一律 Π(1+pct_chg/100) 逐日累乘，
            # 禁用跨除权日的 close 端点比值（krows 已从 watch_date 次日起）
            for _n, _attr in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
                _v = forward_return_pct(krows, _n)
                if _v is not None:  # None = 窗口未满/数据缺失 ⇒ 与原语义一致，不写库
                    setattr(p, _attr, _v)
            updated += 1
        db.commit()
        if updated:
            logger.info("明日关注回填 %d 条", updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning("明日关注回填失败: %s", exc)
    finally:
        db.close()


def compute_watch_stats(days: int = 60) -> dict:
    """明日关注胜率统计（按来源组分组，验证各组次日观察价值）。"""
    from app.models.watch_pick import WatchPick

    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(WatchPick).where(WatchPick.watch_date >= cutoff, WatchPick.pct_1d.isnot(None))
        ).scalars().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()
    if not rows:
        return {"samples": 0, "by_source": [], "overall": None}

    def _win(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(1 for v in vs if v > 0) / len(vs) * 100, 1) if vs else None

    def _avg(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(vs) / len(vs), 2) if vs else None

    overall = {
        "samples": len(rows),
        "win_1d": _win([r.pct_1d for r in rows]),
        "win_3d": _win([r.pct_3d for r in rows]),
        "win_5d": _win([r.pct_5d for r in rows]),
        "avg_1d": _avg([r.pct_1d for r in rows]),
        "avg_3d": _avg([r.pct_3d for r in rows]),
    }

    src_labels = {
        "trend_breakout": "强势突破", "trend_pullback": "回踩低吸", "trend_follow": "趋势跟随",
        "reversal_bottom": "底部反转", "reversal_oversold": "超跌反弹",
        "momentum_limit": "涨停梯队", "momentum_strong": "放量强势",
    }
    by_source = []
    for src in src_labels:
        sub = [r for r in rows if r.source == src]
        if len(sub) < 3:
            continue
        by_source.append(
            {
                "source": src, "label": src_labels[src], "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
                "avg_3d": _avg([r.pct_3d for r in sub]),
            }
        )
    by_source.sort(key=lambda x: -(x.get("win_3d") or 0))
    return {"samples": len(rows), "overall": overall, "by_source": by_source}

