# -*- coding: utf-8 -*-
"""9-08 手动进化（tail-only）：绕过 record_daily_strategies 的网络分支（选股器/行业/建仓
需拉数据源，新浪今晚故障会卡死），仅记录尾盘宝锁定结果（今日唯一选股，3 只，K 线全齐），
再走 回填 → 提炼 → 中枢 round 完整链。DSH 判断数据充分（进化样本=历史 126+3 条）。
"""
import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.database import SessionLocal
from app.models.evolution import StrategyEvolution
from app.services.evolution_service import (
    _load_locked,
    _now,
    _risk_fields,
    _snapshot_environment,
    _tail_dims,
)

TODAY = date.today().isoformat()


def record_tail_only() -> dict:
    db = SessionLocal()
    try:
        env = _snapshot_environment(db)
        locked = _load_locked("tail", TODAY)
        results = (locked.get("results") or [])[:10]
        recorded = 0
        for it in results:
            dims = _tail_dims(db, it.get("symbol"), TODAY)
            exists = (
                db.query(StrategyEvolution)
                .filter(
                    StrategyEvolution.trade_date == TODAY,
                    StrategyEvolution.strategy_type == "tail",
                    StrategyEvolution.symbol == it.get("symbol"),
                )
                .first()
            )
            if exists:
                continue
            db.add(
                StrategyEvolution(
                    trade_date=TODAY,
                    strategy_type="tail",
                    symbol=it.get("symbol"),
                    ts_code=it.get("ts_code") or "",
                    name=it.get("name", ""),
                    score=it.get("composite_score") or it.get("score"),
                    environment=env.get("environment", ""),
                    emotion_phase=env.get("emotion_phase", ""),
                    gate=env.get("gate", ""),
                    direction=it.get("direction", ""),
                    confidence=it.get("confidence", ""),
                    trend_level=it.get("trend_level") or 0,
                    signal_score=it.get("signal_score"),
                    factors=json.dumps({"tail_dims": dims}, ensure_ascii=False),
                    **_risk_fields(it),
                    created_at=_now(),
                )
            )
            recorded += 1
        db.commit()
        print(f"recorded tail: {recorded} (env {env.get('environment')})", flush=True)
        return {"date": TODAY, "recorded": recorded}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print("record FAILED:", exc, flush=True)
        return {"recorded": 0, "error": str(exc)}
    finally:
        db.close()


print(f"start {time.strftime('%H:%M:%S')}", flush=True)
record_tail_only()

from app.services.evolution_service import backfill_evolution, refine_skills

print(f"backfill begin {time.strftime('%H:%M:%S')}", flush=True)
try:
    print("backfilled:", backfill_evolution(), flush=True)
except Exception as e:  # noqa: BLE001
    print("backfill FAILED:", e, flush=True)

print(f"refine begin {time.strftime('%H:%M:%S')}", flush=True)
try:
    print("refined:", refine_skills(), flush=True)
except Exception as e:  # noqa: BLE001
    print("refine FAILED:", e, flush=True)

from app.services.master_strategy_service import run_evolution_round

print(f"round begin {time.strftime('%H:%M:%S')}", flush=True)
try:
    print("round:", run_evolution_round(), flush=True)
except Exception as e:  # noqa: BLE001
    print("round FAILED:", e, flush=True)

print(f"DONE {time.strftime('%H:%M:%S')}", flush=True)
