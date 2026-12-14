# -*- coding: utf-8 -*-
r"""策略档位（2026-12-10 b25 · 老大拍「推送分档」）。

**为什么**：每日推送里只有「早盘宝 / 盘尾宝」两个策略级推送，而 screener 那批（微龙/价值精选/
超跌反弹/动量）根本不推送。老大要的「推送只留正贡献」实际无法按"删策略"实现——
正确做法是**在推送里标出这条策略当前处在什么档位**，让人一眼知道该不该跟。

**档位判据**（与 `watch_failing_strategies.py` 同源，只看 `strategy_evolution` 的 `pct_5d`）：
  · 正贡献：近 N 日 5 日均收益 > 0 且 胜率 ≥ 45%
  · 中性  ：均收益 > 0 或 胜率 ≥ 40%
  · 观察  ：其余（均收益 ≤ 0 且胜率 < 40%）

数据不足（n < 20）⇒ 返回「样本不足」，不硬判。
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.database import SessionLocal
from app.core.logging import get_logger

logger = get_logger("strategy_tier", "calc")

MIN_SAMPLES = 20
_LABEL = {"morning": "早盘宝", "tail": "盘尾宝", "microdragon": "微龙战法",
          "screener_value_pick": "价值精选", "screener_oversold_bounce": "超跌反弹",
          "screener_momentum_mid": "中期动量", "screener_breakout": "强势突破",
          "screener_quality_growth": "质优成长"}


def tier_of(strategy_type: str, days: int = 10) -> dict:
    """返回 {label, tier, win_rate, avg_ret, n}；取不到给 tier='未知'。"""
    label = _LABEL.get(strategy_type, strategy_type)
    db = SessionLocal()
    try:
        # 只取有 pct_5d 的交易日（最新几天还没回填）
        dates = [r[0] for r in db.execute(text(
            "SELECT DISTINCT trade_date FROM strategy_evolution "
            "WHERE strategy_type=:st AND pct_5d IS NOT NULL "
            "ORDER BY trade_date DESC LIMIT :d"), {"st": strategy_type, "d": days}).fetchall()]
        if not dates:
            return {"label": label, "tier": "未知", "win_rate": None, "avg_ret": None, "n": 0}
        # SQLAlchemy 的 text() 不支持 `IN :tuple`（会拼成 `IN ?` 报语法错），
        # 必须展开成命名占位符 ⇒ 2026-12-10 实测踩到，改为动态生成 :d0,:d1...
        ph = ",".join(f":d{i}" for i in range(len(dates)))
        params = {"st": strategy_type, **{f"d{i}": d for i, d in enumerate(dates)}}
        rows = db.execute(text(
            "SELECT pct_5d FROM strategy_evolution "
            f"WHERE strategy_type=:st AND trade_date IN ({ph}) AND pct_5d IS NOT NULL"
        ), params).fetchall()
        vals = [float(r[0]) for r in rows]
    except Exception as exc:  # noqa: BLE001
        logger.warning("策略档位取数失败（%s）：%s", strategy_type, exc)
        return {"label": label, "tier": "未知", "win_rate": None, "avg_ret": None, "n": 0}
    finally:
        db.close()

    if len(vals) < MIN_SAMPLES:
        return {"label": label, "tier": "样本不足", "win_rate": None,
                "avg_ret": round(sum(vals) / len(vals), 2) if vals else None, "n": len(vals)}

    avg = round(sum(vals) / len(vals), 2)
    win = round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1)
    if avg > 0 and win >= 45.0:
        tier = "正贡献"
    elif avg > 0 or win >= 40.0:
        tier = "中性"
    else:
        tier = "观察"
    return {"label": label, "tier": tier, "win_rate": win, "avg_ret": avg, "n": len(vals)}


def push_hint(strategy_type: str) -> str:
    """给推送用的一行提示（取不到就返回空串，绝不影响推送本身）。"""
    try:
        t = tier_of(strategy_type)
        if t["tier"] in ("未知",):
            return ""
        if t["tier"] == "样本不足":
            return f"📊 策略档位：{t['label']} 样本不足（n={t['n']}），不作单"
        return (f"📊 策略档位：{t['tier']}（{t['label']} 近10日 均 {t['avg_ret']:+.2f}% / "
                f"胜率 {t['win_rate']:.0f}%，n={t['n']}）")
    except Exception as exc:  # noqa: BLE001
        logger.warning("策略档位提示生成失败（%s）：%s", strategy_type, exc)
        return ""
