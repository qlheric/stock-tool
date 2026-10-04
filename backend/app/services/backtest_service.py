"""回测引擎：策略历史回测。

规则：
- 进场：某交易日收盘时策略条件全部命中，且当前空仓 → 次日开盘买入
- 出场（任一满足）：
    1. 收盘跌破 MA20（趋势破坏）
    2. 收盘较买入价下跌 >= 硬止损（默认 8%）
    3. 持有超过持有上限（默认 20 个交易日）
- 手续费：买入/卖出各 0.1%（可配）
- 统计：总收益率、年化、交易次数、胜率、盈亏比、最大回撤、夏普

数据基础：indicator_daily（指标缓存）+ kline_daily（K线）。
"""
from __future__ import annotations

import datetime as dt

import numpy as np
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.signals.dimensions import evaluate_technical
from app.signals.trend import analyze_trends

logger = get_logger("backtest", "calc")

FEE_RATE = 0.001  # 单边手续费
STOP_LOSS = 0.08  # 硬止损 8%
MAX_HOLD_DAYS = 20  # 持有上限
SLIPPAGE = 0.001  # 滑点（买入加价、卖出减价，各 0.1%）

# 【成本口径标注 · caliber · r512 · DSH 裁定 20261004-0256 §一.2】
# 本服务用的是**简化口径**（仅 FEE_RATE 单边手续费 ＋ SLIPPAGE 滑点），
# **不含印花税、不含最低佣金（5 元）** ⇒ 与正源 `backend/app/quant/market_rules.py`
# 的精确档（佣金万2.5/最低5元 ＋ 印花税万5 ＋ 过户费）**不可横比**。
# **不并轨**（并轨会变动全部历史回测数字 = 口径变更，未批）；本标注随返回值与报告一并输出。
COST_CALIBER = ("简化口径：不含印花税/最低佣金 ⇒ 与 backend/app/quant/market_rules.py 精确档不可横比")


def _load_history(db, ts_code: str) -> tuple[list, dict]:
    """加载 K 线（升序）并现场重算全部指标。

    回测需要完整历史指标，不依赖 indicator_daily 缓存（缓存仅最近 400 天）。
    """
    from app.services.indicator_service import kline_to_df
    from app.indicators import compute_all

    krows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code)
            .order_by(KlineDaily.trade_date.asc())
        )
        .scalars()
        .all()
    )
    if not krows:
        return [], {}

    df = compute_all(kline_to_df(list(krows)))
    indicators = {}
    for _, row in df.iterrows():
        date = str(row["date"])[:10]
        indicators[date] = _IndicatorRowProxy(row)
    return list(krows), indicators


class _IndicatorRowProxy:
    """将计算出的指标 DataFrame 行包装为属性访问对象（NaN -> None）。"""

    _FIELDS = (
        "ma5", "ma10", "ma20", "ma60",
        "macd_dif", "macd_dea", "macd",
        "kdj_k", "kdj_d", "rsi6", "rsi14",
        "vol_ratio", "atr", "boll_upper", "boll_lower",
    )

    def __init__(self, row):
        for col in self._FIELDS:
            v = row.get(col)
            if v is None or (hasattr(v, "__float__") and v != v):  # NaN
                setattr(self, col, None)
            else:
                setattr(self, col, float(v) if hasattr(v, "__float__") else None)


def _limit_pct(symbol: str) -> float:
    """涨跌停幅度（按代码区分市场）。"""
    if symbol.startswith(("30", "68")):
        return 0.20  # 创业板 30 / 科创板 68
    if symbol.startswith(("8", "4", "92")):
        return 0.30  # 北交所
    return 0.10  # 主板


def _is_limit_up(k) -> bool:
    """是否涨停（open 或 close 触及涨停价）。"""
    if not k.pre_close or k.pre_close <= 0:
        return False
    limit = _limit_pct(k.ts_code.split(".")[0] if hasattr(k, "ts_code") else "")
    # 用收盘价相对昨收判断（近似涨停：涨幅 >= limit - 0.5%）
    if k.close and k.close >= k.pre_close * (1 + limit - 0.005):
        return True
    return False


def _is_limit_down(k) -> bool:
    """是否跌停。"""
    if not k.pre_close or k.pre_close <= 0:
        return False
    limit = _limit_pct(k.ts_code.split(".")[0] if hasattr(k, "ts_code") else "")
    if k.close and k.close <= k.pre_close * (1 - limit + 0.005):
        return True
    return False


def _conditions_hit(klines: list, indicators: dict, idx: int, conditions: list[str]) -> bool:
    """判断第 idx 日是否命中全部条件（技术面条件，复用 evaluate_technical 信号）。"""
    if idx < 30:
        return False
    # 截取截至 idx 的数据窗口
    window = klines[: idx + 1]
    target_date = klines[idx].trade_date
    window_ind = {d: v for d, v in indicators.items() if d <= target_date}
    if not window_ind:
        return False

    # 技术面条件 -> 用 evaluate_technical 的信号分值映射
    tech = evaluate_technical(window, window_ind)
    signals = {s["name"] for s in tech["signals"]}

    # 条件名到信号名映射
    cond_map = {
        "ma_bullish": "均线多头",
        "price_above_ma20": "站上MA20",
        "macd_golden_cross": "MACD金叉",
        "kdj_golden_cross": "KDJ金叉",
        "rsi_oversold": "RSI超卖",
        "rsi_overbought": "RSI超买",
        "volume_surge": "放量上涨",
        "breakout_60d": "突破60日新高",
    }
    for c in conditions:
        sig_name = cond_map.get(c)
        if sig_name and sig_name not in signals:
            return False
    return True


def run_backtest(
    ts_code: str,
    conditions: list[str],
    start_date: str = "",
    end_date: str = "",
    stop_loss: float = STOP_LOSS,
    max_hold_days: int = MAX_HOLD_DAYS,
    fee_rate: float = FEE_RATE,
) -> dict:
    """运行回测。返回统计结果与交易明细。"""
    db = SessionLocal()
    try:
        stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        if stock is None:
            return {"error": f"股票 {ts_code} 不存在"}
        klines, indicators = _load_history(db, ts_code)
        if len(klines) < 100:
            return {"error": "历史数据不足（<100 交易日）"}

        # 时间过滤
        if start_date:
            klines = [k for k in klines if k.trade_date >= start_date]
        if end_date:
            klines = [k for k in klines if k.trade_date <= end_date]
        if len(klines) < 60:
            return {"error": "区间内数据不足（<60 交易日）"}

        # ---- 交易模拟 ----
        # 无未来函数：信号在 T 日收盘确认，T+1 日开盘成交
        trades = []  # {buy_date, buy_price, sell_date, sell_price, pnl, pnl_pct, hold_days}
        equity = []  # (date, equity) 每日市值曲线
        cash = 1.0  # 初始资金归一化
        position = None  # {buy_date, buy_price, buy_idx, qty}
        pending_buy = None  # 待次日开盘买入 {signal_idx}

        for idx, k in enumerate(klines):
            if k.close is None or k.open is None:
                continue

            # 记录持仓市值（按收盘价）
            if position:
                equity.append((k.trade_date, position["qty"] * k.close + cash))
            else:
                equity.append((k.trade_date, cash))

            # 出场判断（持仓中）
            if position:
                hold_days = idx - position["buy_idx"]
                close = k.close
                ma20 = indicators.get(k.trade_date)
                below_ma20 = ma20 and ma20.ma20 and close < ma20.ma20
                loss_hit = close <= position["buy_price"] * (1 - stop_loss)
                time_hit = hold_days >= max_hold_days

                if below_ma20 or loss_hit or time_hit:
                    # 卖出：若跌停（close 跌停）则卖不出，顺延到下一日
                    if _is_limit_down(k):
                        pass  # 跌停卖不出，继续持有
                    else:
                        sell_price = close * (1 - fee_rate - SLIPPAGE)
                        pnl_pct = (sell_price - position["buy_price"]) / position["buy_price"]
                        trades.append(
                            {
                                "buy_date": position["buy_date"],
                                "buy_price": round(position["buy_price"], 3),
                                "sell_date": k.trade_date,
                                "sell_price": round(sell_price, 3),
                                "pnl_pct": round(pnl_pct * 100, 2),
                                "hold_days": hold_days,
                                "reason": "跌破MA20" if below_ma20 else "止损" if loss_hit else "持有到期",
                            }
                        )
                        cash = position["qty"] * sell_price
                        position = None

            # 进场判断（空仓且条件命中）→ 记录信号，次日开盘买入
            if position is None and pending_buy is None and _conditions_hit(klines, indicators, idx, conditions):
                pending_buy = idx

            # 执行待买入（次日开盘价）
            if position is None and pending_buy is not None and pending_buy < idx:
                # 若涨停（open 涨停）则买不进，放弃本次信号
                if not _is_limit_up(k):
                    buy_price = k.open * (1 + fee_rate + SLIPPAGE)
                    position = {
                        "buy_date": k.trade_date,
                        "buy_price": buy_price,
                        "buy_idx": idx,
                        "qty": cash / buy_price,
                    }
                    cash = 0.0
                pending_buy = None

        # 期末平仓（若仍持仓，按最后收盘价）
        # 修复 2026-10-03（DSH 派单 20261002-2210 · Q7）：原为 `* (1 - fee_rate)`，
        # 与本文件 :206 卖出路径 `* (1 - fee_rate - SLIPPAGE)` 不一致
        # ⇒ 期末仍持仓的策略卖出价被系统性高估 0.1%（收益偏乐观）。补回滑点项。
        if position:
            last_close = klines[-1].close
            sell_price = last_close * (1 - fee_rate - SLIPPAGE)
            pnl_pct = (sell_price - position["buy_price"]) / position["buy_price"]
            trades.append(
                {
                    "buy_date": position["buy_date"],
                    "buy_price": round(position["buy_price"], 3),
                    "sell_date": klines[-1].trade_date,
                    "sell_price": round(sell_price, 3),
                    "pnl_pct": round(pnl_pct * 100, 2),
                    "hold_days": len(klines) - 1 - position["buy_idx"],
                    "reason": "期末平仓",
                }
            )

        # ---- 统计 ----
        stats = _compute_stats(klines, trades, equity, conditions)

        return {
            "ts_code": ts_code,
            "name": stock.name,
            "conditions": conditions,
            "start": klines[0].trade_date,
            "end": klines[-1].trade_date,
            "trades": trades,
            "stats": stats,
            "equity_curve": equity[-200:],  # 最多 200 个点
            "caliber": COST_CALIBER,  # 成本口径标注（r512 · 与 market_rules 精确档不可横比）
        }
    finally:
        db.close()


def _compute_stats(klines: list, trades: list, equity: list, conditions: list) -> dict:
    """回测统计。"""
    n_days = max(1, len(klines))
    total_return = 0.0
    if equity:
        total_return = (equity[-1][1] - 1.0) * 100

    # 年化（按 250 交易日）
    years = n_days / 250
    annualized = ((1 + total_return / 100) ** (1 / years) - 1) * 100 if years > 0 and total_return > -100 else 0.0

    # 胜率与盈亏
    wins = [t for t in trades if t["pnl_pct"] > 0]
    losses = [t for t in trades if t["pnl_pct"] <= 0]
    win_rate = len(wins) / len(trades) * 100 if trades else 0.0
    avg_win = np.mean([t["pnl_pct"] for t in wins]) if wins else 0.0
    avg_loss = abs(np.mean([t["pnl_pct"] for t in losses])) if losses else 0.0
    profit_factor = (sum(t["pnl_pct"] for t in wins) / abs(sum(t["pnl_pct"] for t in losses))
                     if losses and sum(t["pnl_pct"] for t in losses) != 0 else (99.0 if wins else 0.0))

    # 最大回撤（基于收盘 equity 曲线）
    max_drawdown = 0.0
    peak = 1.0
    for _, eq in equity:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100 if peak > 0 else 0
        if dd > max_drawdown:
            max_drawdown = dd

    # 夏普（日收益，年化）
    returns = []
    prev_eq = None
    for _, eq in equity:
        if prev_eq is not None and prev_eq > 0:
            returns.append(eq / prev_eq - 1)
        prev_eq = eq
    sharpe = 0.0
    if len(returns) > 1:
        std = np.std(returns)
        if std > 0:
            sharpe = np.mean(returns) / std * np.sqrt(250)

    return {
        "total_return": round(total_return, 2),
        "annualized": round(annualized, 2),
        "trade_count": len(trades),
        "win_rate": round(win_rate, 1),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "profit_factor": round(profit_factor, 2),
        "max_drawdown": round(max_drawdown, 2),
        "sharpe": round(sharpe, 2),
        "days": n_days,
        "period": f"{klines[0].trade_date} ~ {klines[-1].trade_date}",
    }
