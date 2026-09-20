"""组合级回测：基于选股历史记录，统计"等权组合"整体收益 + 按市场环境分档。

与单股回测的区别：
- 单股回测：一只股票按条件进出场
- 组合回测：每天选出的 N 只股票等权买入，统计组合整体表现（更接近真实持仓）

数据来源：tail_pick / morning_pick / dragon_pick（选股历史，含 pick_date + close + 回填涨跌）。

市场环境分档：
- 判定口径**唯一真源** = `market_environment_service.judge_environment`（收盘价 vs 20 日线 + 20 日线斜率），
  本模块**不得**再写第二套口径（v1.8.4 真源戒律）。
- 指数取数走真源 `index_service.get_index_kline`（指数不落库、只能在线取），**整个回测只取一次**，
  再按每个选股日切片判定当日环境，避免逐行建连 / 逐行取数。
- 分档统计各环境下策略的真实表现，避免"牛市有效、熊市失效"的假象。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.dragon_pick import DragonPick
from app.models.morning_pick import MorningPick
from app.models.rebound_trigger import ReboundTrigger
from app.models.tail_pick import TailPick

logger = get_logger("portfolio_backtest", "calc")

PICK_MODELS = {
    "tail": TailPick,
    "morning": MorningPick,
    "dragon": DragonPick,
    "rebound": ReboundTrigger,
}


def _regime_series(days: int = 150) -> list[tuple[str, str]]:
    """取上证指数日线，返回按时间升序的 (trade_date, env) 序列。

    环境判定调用真源 `judge_environment`（禁止自造第二套口径）；指数不落库，
    故走真源 `get_index_kline` 在线取一次，供所有选股日切片复用。
    数据不足（<25 根）时真源返回 unknown，该日不分档。
    指数取数失败不抛异常，返回空列表（调用方据此判为「未分档」）。
    """
    from app.services.index_service import get_index_kline
    from app.services.market_environment_service import judge_environment

    try:
        data = get_index_kline("000001", days=days)
    except Exception as exc:  # noqa: BLE001
        logger.error("组合回测取上证指数失败，本轮不分档：%s", exc, exc_info=True)
        return []

    klines = (data or {}).get("klines") or []
    series: list[tuple[str, str]] = []
    closes: list[float] = []
    for k in klines:  # 真源要求升序且无空值，空值行直接跳过（与 get_market_environment 同法）
        if k.get("close") is None:
            continue
        closes.append(float(k["close"]))
        series.append((str(k["trade_date"])[:10], judge_environment(closes)["env"]))
    return series


def _regime_at(series: list[tuple[str, str]], pick_date: str) -> str:
    """取选股日「当日或之前最近一个交易日」的环境档（series 升序）。"""
    reg = "unknown"
    for d, env in series:
        if d <= pick_date:
            reg = env
        else:
            break
    return reg


def portfolio_backtest(source: str = "tail", days: int = 90) -> dict:
    """组合级回测：选股历史等权组合表现 + 市场环境分档。

    返回：
    - overall: 组合整体（每只选股按回填的 1/3/5 日收益等权平均）
    - by_regime: 按市场环境（牛/熊/震荡）分档的胜率与收益
    """
    model = PICK_MODELS.get(source)
    if model is None:
        return {"error": f"未知选股来源 {source}"}

    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(model).where(model.pick_date >= cutoff, model.pct_1d.isnot(None))
        ).scalars().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    if not rows:
        return {"samples": 0, "overall": None, "by_regime": []}

    def _win(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(1 for v in vs if v > 0) / len(vs) * 100, 1) if vs else None

    def _avg(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(vs) / len(vs), 2) if vs else None

    p1 = [r.pct_1d for r in rows]
    p3 = [r.pct_3d for r in rows]
    p5 = [r.pct_5d for r in rows]

    overall = {
        "samples": len(rows),
        "win_1d": _win(p1),
        "win_3d": _win(p3),
        "win_5d": _win(p5),
        "avg_1d": _avg(p1),
        "avg_3d": _avg(p3),
        "avg_5d": _avg(p5),
    }

    # 按市场环境分档：真源口径 judge_environment，指数序列取一次后逐日切片
    from collections import defaultdict

    series = _regime_series(days=max(days + 60, 120))
    regime_rows = defaultdict(list)
    for r in rows:
        regime_rows[_regime_at(series, r.pick_date)].append(r)

    by_regime = []
    for reg in ("牛", "熊", "震荡"):
        sub = regime_rows.get(reg, [])
        if len(sub) < 3:
            continue
        by_regime.append(
            {
                "regime": reg,
                "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
                "avg_5d": _avg([r.pct_5d for r in sub]),
            }
        )

    if not series:  # 指数不可得 ⇒ 明写「未分档」，不与「分档后样本不足」混同（防假完成态）
        return {
            "samples": len(rows),
            "overall": overall,
            "by_regime": [],
            "regime_note": "指数数据不可用，未分档",
        }
    return {"samples": len(rows), "overall": overall, "by_regime": by_regime}
