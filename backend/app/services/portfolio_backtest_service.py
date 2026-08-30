"""组合级回测：基于选股历史记录，统计"等权组合"整体收益 + 按市场环境分档。

与单股回测的区别：
- 单股回测：一只股票按条件进出场
- 组合回测：每天选出的 N 只股票等权买入，统计组合整体表现（更接近真实持仓）

数据来源：tail_pick / morning_pick / dragon_pick（选股历史，含 pick_date + close + 回填涨跌）。

市场环境分档：
- 通过指数（上证）区间涨跌判断：区间涨 >5% = 牛市，<-5% = 熊市，否则震荡
- 分档统计各环境下策略的真实表现，避免"牛市有效、熊市失效"的假象。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.dragon_pick import DragonPick
from app.models.kline import KlineDaily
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


def _market_regime_before(pick_date: str, lookback: int = 20) -> str:
    """判断选股日之前的市场环境（用上证指数过去 lookback 日涨跌）。"""
    db = SessionLocal()
    try:
        rows = db.execute(
            select(KlineDaily)
            .where(
                KlineDaily.ts_code == "000001.SH",
                KlineDaily.trade_date <= pick_date,
            )
            .order_by(KlineDaily.trade_date.desc())
            .limit(lookback + 1)
        ).scalars().all()
    finally:
        db.close()
    if len(rows) < 2:
        return "震荡"
    rows = list(reversed(rows))
    ret = (rows[-1].close / rows[0].close - 1) * 100
    if ret > 5:
        return "牛市"
    if ret < -5:
        return "熊市"
    return "震荡"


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

    # 按市场环境分档：用选股日「之前 20 个交易日」的上证指数涨跌判断所处环境
    from collections import defaultdict

    regime_rows = defaultdict(list)
    for r in rows:
        reg = _market_regime_before(r.pick_date, lookback=20)
        regime_rows[reg].append(r)

    for reg in ("牛市", "熊市", "震荡"):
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

    return {"samples": len(rows), "overall": overall, "by_regime": by_regime}
