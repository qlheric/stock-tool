"""影子模式服务（三件套接入的胶水层）—— 2026-09-11 立。

职责：把「方向过滤 + 环境闸门」接进三入口，但**先影子、后切换**——
  1. 组装 turn_map（vol/MA60，读 kline_daily）；
  2. 调 apply_direction_filter 得 kept/excluded + 软加权 score_adj；
  3. 把旧（score_old）/新（score_new）两组并列落 shadow_pick；
  4. 对外输出是否切换由 three_piece_config.DIR_FILTER_ACTIVE 决定（默认 False=不改输出）。

设计约束：本模块对三入口只暴露一个 `apply_direction_shadow(...)`，入口各自一行调用；
内部任何 DB/数据源异常都吞掉记日志（影子是旁路观测，**绝不能**把主选股链打挂）。
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.shadow_pick import ShadowPick
from app.services.direction_filter import (
    DirectionFilterConfig,
    apply_direction_filter,
    compute_ret20,
    compute_turn_proxy,
)
from app.services.three_piece_config import (
    DIR_FILTER_ACTIVE,
    DIR_FILTER_PCT,
    DIR_WEIGHT,
    ENV_GATE_MODE,
    GATE_SHADOW,
)

logger = get_logger("shadow", "calc")


def _fnum(v) -> float | None:
    """安全转 float（None/非数值 → None）。"""
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def build_turn_map(db, ts_codes: list[str], window: int = 60, limit: int = 90) -> dict[str, float | None]:
    """组装 ts_code → turn_proxy（vol/MA60）。

    反前视：只取最近 `limit` 根 K 线（升序，末元素=最新），交给 compute_turn_proxy
    用最后 `window` 根计算；历史不足 → None（模块侧放行，不误杀）。
    """
    turn_map: dict[str, float | None] = {}
    for code in ts_codes:
        if not code:
            continue
        try:
            rows = (
                db.execute(
                    select(KlineDaily.vol)
                    .where(KlineDaily.ts_code == code)
                    .order_by(KlineDaily.trade_date.desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            vols = [float(v) for v in reversed(rows) if v is not None]
            turn_map[code] = compute_turn_proxy(vols, window=window)
        except Exception:  # noqa: BLE001
            turn_map[code] = None
    return turn_map


def build_ret_map(db, ts_codes: list[str], window: int = 20, limit: int = 40) -> dict[str, float | None]:
    """组装 ts_code → ret20（20 日累计收益，pct_chg 累乘）。低值 = 反转（超跌）。

    反前视：只取最近 `limit` 根 K 线，交给 compute_ret20 用最后 `window` 根；
    历史不足 → None（模块侧放行，不误杀）。
    """
    ret_map: dict[str, float | None] = {}
    for code in ts_codes:
        if not code:
            continue
        try:
            rows = (
                db.execute(
                    select(KlineDaily.pct_chg)
                    .where(KlineDaily.ts_code == code)
                    .order_by(KlineDaily.trade_date.desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            returns = [float(v) / 100.0 for v in reversed(rows) if v is not None]
            ret_map[code] = compute_ret20(returns, window=window)
        except Exception:  # noqa: BLE001
            ret_map[code] = None
    return ret_map


def _run_filter(items: list[dict], score_key: str, factor_map: dict, cfg: DirectionFilterConfig,
                direction: str = "lowturn"):
    """对候选做方向过滤（纯计算，不落库）。返回 (kept, excluded)。

    direction="lowturn" 用 turn_proxy；direction="reversal" 用 ret20（超跌保留、追涨剔除）。
    """
    # 注入 score（软加权读取 `score` 字段），浅拷贝保证不改原条目
    cands = [dict(it) | {"score": it.get(score_key)} for it in items]
    if direction == "reversal":
        res = apply_direction_filter(cands, None, cfg, direction="reversal", ret_map=factor_map)
    else:
        res = apply_direction_filter(cands, factor_map, cfg)
    return res["kept"], res["excluded"]


def _regime_state(date: str) -> str | None:
    """读当日环境四态（只读，异常返回 None=闸门不生效）。"""
    try:
        from app.services.regime_service import get_market_state

        return get_market_state(date, mode=ENV_GATE_MODE).get("state")
    except Exception:  # noqa: BLE001
        return None


def record_shadow(db, strategy: str, date: str, kept: list[dict], excluded: list[dict],
                  score_key: str, regime: str | None) -> int:
    """把旧/新两组落 shadow_pick（幂等：同 date+strategy+ts_code 只写一次）。"""
    written = 0

    def _upsert(r: dict, action: str) -> None:
        nonlocal written
        code = str(r.get("ts_code") or "")
        if not code:
            return
        exists = db.execute(
            select(ShadowPick).where(
                ShadowPick.date == date,
                ShadowPick.strategy == strategy,
                ShadowPick.ts_code == code,
            )
        ).scalar_one_or_none()
        if exists:
            return
        db.add(
            ShadowPick(
                date=date,
                strategy=strategy,
                ts_code=code,
                symbol=str(r.get("symbol") or ""),
                name=str(r.get("name") or ""),
                score_old=_fnum(r.get(score_key)),
                score_new=_fnum(r.get("score_adj")) if action == "kept" else None,
                dir_pct=_fnum(r.get("dir_pct")),
                regime=regime,
                action=action,
            )
        )
        written += 1

    for r in kept:
        _upsert(r, "kept")
    for r in excluded:
        _upsert(r, "excluded")
    if written:
        db.commit()
    return written


def apply_direction_shadow(strategy: str, items: list[dict], score_key: str,
                           date: str | None = None, db=None) -> list[dict]:
    """三入口统一接入点：方向过滤 + 影子落库，返回 kept（含 score_adj/dir_pct）。

    - 对外输出默认不变（DIR_FILTER_ACTIVE=False），只写影子表；
    - kept 供调用方在 DIR_FILTER_ACTIVE=True 时经 switch_output 切换输出；
    - 内部异常一律吞掉记日志，返回原 items（旁路不得打挂主链）。
    """
    if not items:
        return []
    date = date or dt.date.today().isoformat()
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        ts_codes = [str(it.get("ts_code") or "") for it in items]
        try:
            turn_map = build_turn_map(db, ts_codes)
        except Exception as exc:  # noqa: BLE001
            logger.warning("影子 turn_map 组装失败（放行）: %s", exc)
            turn_map = {}
        cfg = DirectionFilterConfig(pct_cap=DIR_FILTER_PCT, soft_weight=DIR_WEIGHT, enabled=True)
        kept, excluded = _run_filter(items, score_key, turn_map, cfg)
        regime = None
        try:
            regime = _regime_state(date)
            record_shadow(db, strategy, date, kept, excluded, score_key, regime)
        except Exception as exc:  # noqa: BLE001
            logger.warning("影子落库失败（不影响主链）: %s", exc)
        # 反转方向影子（2026-09-22 方向扫描：反转是唯一历史真 alpha，影子并列对比验证）
        try:
            ret_map = build_ret_map(db, ts_codes)
            kept_rev, excluded_rev = _run_filter(items, score_key, ret_map, cfg, direction="reversal")
            record_shadow(db, strategy + "_reversal", date, kept_rev, excluded_rev, score_key, regime)
        except Exception as exc:  # noqa: BLE001
            logger.warning("反转方向影子落库失败（不影响主链）: %s", exc)
        # 动态因子组合影子（2026-09-22 AlphaForge 简化版：每期按滚动 IC 选 top-3 因子 + 定向合成）
        # 实测：动态 top3 = +50.2%/回撤 15.2%/夏普 1.33，优于单方向（回撤砍 38%、夏普提 33%）。
        try:
            from app.services.factor_combo_service import apply_factor_combo

            combo = apply_factor_combo(items, date=date, db=db, top_n=3, score_key=score_key)
            record_shadow(db, strategy + "_combo", date, combo, [], score_key, regime)
        except Exception as exc:  # noqa: BLE001
            logger.warning("动态因子组合影子落库失败（不影响主链）: %s", exc)
        # 三件套接入②：环境闸门（先影子后拦截；GATE_SHADOW=True 时**不改对外输出**）。
        # 判定对象 = 实际会出手的那批：方向过滤未切换时是 items，切换后是 kept。
        try:
            from app.services.regime_gate import apply_gate_shadow

            actual = kept if DIR_FILTER_ACTIVE else items
            verdict = apply_gate_shadow(strategy, actual, score_key, date=date, db=db, state=regime)
            # 🔴 2026-09-18 切真（DSH 单 `20260918-1450-…`）：GATE_SHADOW=False 时**必须消费
            #    `blocked`** —— 只翻配置不消费返回值的话，输出零变化、仅日志文案从「影子模式」
            #    变成「真拦截」（假切真）。命中停手态 ⇒ 本入口本轮不出手（返回空候选）。
            if not GATE_SHADOW and verdict.get("blocked"):
                logger.warning(
                    "环境闸门真拦截：%s 入口 %d 只候选在「%s」停手（档案 %s）→ 本轮不出手",
                    strategy, len(actual), verdict.get("state"), verdict.get("profile"))
                return []
        except Exception as exc:  # noqa: BLE001
            logger.warning("环境闸门影子失败（放行）: %s", exc)
        return kept
    except Exception as exc:  # noqa: BLE001
        logger.warning("影子方向过滤失败（返回原候选）: %s", exc)
        return items
    finally:
        if own_db:
            db.close()


def switch_output(kept: list[dict], score_key: str) -> list[dict]:
    """DIR_FILTER_ACTIVE=True 时切换对外输出：把软加权 score_adj 写回 score_key 并重排。

    仅在影子报告累积 ≥10 交易日、DSH 拍板后使用；当前默认不调用。
    """
    for it in kept:
        if it.get("score_adj") is not None:
            it[score_key] = round(float(it["score_adj"]), 1)
    kept.sort(key=lambda x: -(x.get(score_key) or 0))
    return kept
