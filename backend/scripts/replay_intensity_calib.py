# -*- coding: utf-8 -*-
"""情绪强度计回放校准表（任务17，2026-09-03）。

用隔离测试库历史数据，重算情绪强度计在已知情绪周期日的强度值，供 DSH 校准
40/25/15 三档阈值。只读，绝不写生产库。

数据源（全部历史落库，离线，复用生产映射函数保持口径一致）：
  A emotion_score ← emotion_daily 已回填（K线成分历史真实；涨跌比/跌停两项含回填时实时污染）
  B 1进2 晋级率   ← zt_pool 历史精确重算（tier_promotion 的 2 档 rate）
  C 涨跌家数比    ← emotion_daily.up_count/down_count（⚠️ 乐咕无历史接口，是回填时实时值）
  D 跌停家数      ← emotion_daily.limit_down_count（⚠️ 同上）

用法（只在隔离测试库跑，绝不指向生产库）：
    DATABASE_URL=sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db SCHEDULER_ENABLED=false \
    .venv/Scripts/python.exe -m scripts.replay_intensity_calib --days 15
"""
import argparse

from sqlalchemy import select

from app import models  # noqa: F401  注册全部 ORM 模型
from app.core.database import SessionLocal
from app.models.emotion import EmotionDaily
from app.models.zt_pool import ZtPool
from app.services.emotion_service import (
    _compose_intensity, _map_big_face, _map_breadth, _map_promo_1to2,
)
from app.services.market_struct_service import tier_promotion


def _level(iv: float) -> str:
    if iv >= 40:
        return "正常"
    if iv >= 25:
        return "软收紧(≤5)"
    if iv >= 15:
        return "中收紧(砍半+≥75)"
    return "硬收紧(不选股)"


def main() -> None:
    ap = argparse.ArgumentParser(description="情绪强度计回放校准表")
    ap.add_argument("--days", type=int, default=15, help="回放最近 N 个交易日")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        emo_dates = db.execute(
            select(EmotionDaily.trade_date).order_by(EmotionDaily.trade_date.desc())
        ).scalars().all()
        zt_dates = db.execute(
            select(ZtPool.trade_date).distinct().order_by(ZtPool.trade_date.desc())
        ).scalars().all()
        print(f"[探查] emotion_daily {len(emo_dates)} 天，范围 {emo_dates[-1] if emo_dates else '--'} ~ {emo_dates[0] if emo_dates else '--'}")
        print(f"[探查] zt_pool {len(zt_dates)} 个交易日，范围 {zt_dates[-1] if zt_dates else '--'} ~ {zt_dates[0] if zt_dates else '--'}")

        recent = zt_dates[: args.days]
        print(f"\n{'日期':<12}{'phase':<6}{'A情绪':>7}{'B1进2%':>8}{'C涨跌比':>10}{'D跌停':>6}{'强度':>7}  {'档位'}")
        print("-" * 80)
        for day in recent:
            emo = db.execute(
                select(EmotionDaily).where(EmotionDaily.trade_date == day)
            ).scalar_one_or_none()

            prev = db.execute(
                select(ZtPool.trade_date).where(ZtPool.trade_date < day)
                .order_by(ZtPool.trade_date.desc()).limit(1)
            ).scalar_one_or_none()
            rate_1to2 = None
            if prev:
                today_rows = db.execute(select(ZtPool).where(ZtPool.trade_date == day)).scalars().all()
                yday_rows = db.execute(select(ZtPool).where(ZtPool.trade_date == prev)).scalars().all()
                tier = tier_promotion(
                    [{"symbol": r.symbol, "limit_days": r.limit_days or 1} for r in today_rows],
                    [{"symbol": r.symbol, "limit_days": r.limit_days or 1} for r in yday_rows],
                )
                rate_1to2 = tier.get(2, {}).get("rate")

            if emo is None:
                print(f"{day:<12}{'--':<6}{'--':>7}{rate_1to2 if rate_1to2 is not None else '--':>8}{'--':>10}{'--':>6}{'--':>7}  无 emotion_daily 记录")
                continue

            sig_a = emo.emotion_score
            # 口径对齐生产 calc_emotion_intensity：涨跌家数不可得（up+down<=0）时信号 C/D 一并置空
            up, down = emo.up_count, emo.down_count
            breadth_ok = (up or 0) + (down or 0) > 0
            sig_c = _map_breadth(up, down)
            sig_d = _map_big_face(emo.limit_down_count) if breadth_ok else None
            comp = _compose_intensity({
                "emotion": sig_a,
                "promo_1to2": _map_promo_1to2(rate_1to2),
                "breadth": sig_c,
                "big_face": sig_d,
            })
            if comp is None:
                print(f"{day:<12}{emo.emotion_phase or '--':<6}{sig_a if sig_a is not None else '--':>7}{rate_1to2 if rate_1to2 is not None else '--':>8}{'--':>10}{emo.limit_down_count if emo.limit_down_count is not None else '--':>6}{'--':>7}  全信号缺失")
                continue

            iv = comp["intensity"]
            ratio = f"{emo.up_count}/{emo.down_count}" if (emo.up_count is not None and emo.down_count is not None) else "--"
            mark = "(降级)" if comp["degraded"] else ""
            print(f"{day:<12}{emo.emotion_phase or '--':<6}{sig_a if sig_a is not None else '--':>7}{rate_1to2 if rate_1to2 is not None else '--':>8}{ratio:>10}{emo.limit_down_count if emo.limit_down_count is not None else '--':>6}{iv:>7}  {_level(iv)} {mark}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
