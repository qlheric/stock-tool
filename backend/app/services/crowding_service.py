# -*- coding: utf-8 -*-
"""拥挤度开关（B4 最小版 · 2026-12-16 · Antigravity 交叉审计方案）。

设计口径（`2026-10-13 v3 §8` / L913）：
  板块换手率 > 全市场均值 2 倍 且 板块指数（成分股日均涨跌幅累乘）创 60 个交易日新高 ⇒ 拥挤。
  —— 数据全部复用现有表，零新表零新采集：
    · `daily_basic_hist(ts_code, trade_date, circ_mv, turnover_rate)`（每日 20:40 维护；无 ORM，raw SQL）
    · `kline_daily(ts_code, trade_date, pct_chg)`
    · `stock_board(symbol 6位, board)`（按 6 位 symbol 关联；成分 < 5 只的板块跳过）
  反前视：只用 `trade_date <= as_of` 的全部数据（取 <= as_of 的最近一日为计算日）。
  开关：`settings.crowding_gate_enabled`（默认 False）——默认不开只读接口可查；
        开启后 `winning_pick_service` 对拥挤板块的候选 `position_cap` 5.0 → 2.5（经 S1 统一入口 crowding_scale=0.5）。
  辅助（不叠扣）：小盘(20%~50%)/大盘(前20%) 成交额占比 —— 本最小版**未实现**（只做主开关），记待办。
"""
from __future__ import annotations

from sqlalchemy import text

TURNOVER_RATIO_THRESHOLD = 2.0
HIGH_WINDOW = 60
MIN_BOARD_MEMBERS = 5
CROWDED_SCALE = 0.5


def is_crowded(turnover_ratio: float | None, is_new_high: bool) -> bool:
    """拥挤判据（纯函数）：换手比 > 2 且 创 60 日新高。缺数 ⇒ False（保守不扣）。"""
    if turnover_ratio is None:
        return False
    return bool(turnover_ratio > TURNOVER_RATIO_THRESHOLD and is_new_high)


def crowding_scale_of(turnover_ratio: float | None, is_new_high: bool) -> float:
    """拥挤 → 0.5；否则 1.0。"""
    return CROWDED_SCALE if is_crowded(turnover_ratio, is_new_high) else 1.0


def _new_high(nav_series: list[float]) -> bool:
    """净值序列是否在最后一日创窗口内（≤60）新高。"""
    if not nav_series:
        return False
    window = nav_series[-HIGH_WINDOW:]
    return nav_series[-1] >= max(window) - 1e-12


def compute_board_crowding(board_rows: list[dict], board_pct_series: dict[str, list[tuple[str, float]]],
                           market_avg: float | None) -> list[dict]:
    """纯函数：board_rows=[{board, sym, turnover_rate}]，board_pct_series={board: [(date, avg_pct), ...]}。

    返回 [{board, members, avg_turnover, turnover_ratio, is_new_high, crowded, crowding_scale}]。
    """
    from collections import defaultdict

    boards: dict[str, dict[str, float]] = defaultdict(dict)
    for r in board_rows:
        b = r.get("board")
        if not b or r.get("turnover_rate") is None:
            continue
        boards[b][r.get("sym")] = float(r["turnover_rate"])
    out: list[dict] = []
    if not market_avg or market_avg <= 0:
        return out
    for b, syms in boards.items():
        if len(syms) < MIN_BOARD_MEMBERS:
            continue
        avg_tr = sum(syms.values()) / len(syms)
        ratio = avg_tr / market_avg
        series = board_pct_series.get(b) or []
        nav = 1.0
        navs: list[float] = []
        for _d, pct in series:
            nav *= (1.0 + float(pct) / 100.0)
            navs.append(nav)
        nh = _new_high(navs)
        crowded = is_crowded(ratio, nh)
        out.append({"board": b, "members": len(syms), "avg_turnover": round(avg_tr, 4),
                    "turnover_ratio": round(ratio, 3), "is_new_high": nh,
                    "crowded": crowded, "crowding_scale": CROWDED_SCALE if crowded else 1.0})
    out.sort(key=lambda x: (-x["crowded"], -x["turnover_ratio"]))
    return out


def get_crowding(as_of: str | None = None, db=None) -> dict:
    """读库计算拥挤度（只读）。返回 {as_of, enabled, market_avg_turnover, boards, crowded_symbols, error}。"""
    from collections import defaultdict

    from app.core.database import SessionLocal
    from app.core.config import settings

    own = db is None
    if own:
        db = SessionLocal()
    try:
        d = db.execute(text("SELECT MAX(trade_date) FROM daily_basic_hist WHERE trade_date <= :d"),
                       {"d": as_of or "9999-12-31"}).scalar()
        if not d:
            return {"as_of": None, "enabled": bool(getattr(settings, "crowding_gate_enabled", False)),
                    "boards": [], "crowded_symbols": [], "error": "daily_basic_hist 无数据"}
        market_avg = db.execute(
            text("SELECT AVG(turnover_rate) FROM daily_basic_hist WHERE trade_date=:d AND turnover_rate IS NOT NULL"),
            {"d": d}).scalar()
        rows = db.execute(text("""
            SELECT sb.board AS board, substr(h.ts_code,1,6) AS sym, h.turnover_rate AS turnover_rate
            FROM daily_basic_hist h JOIN stock_board sb ON sb.symbol = substr(h.ts_code,1,6)
            WHERE h.trade_date = :d AND h.turnover_rate IS NOT NULL
        """), {"d": d}).fetchall()
        board_rows = [{"board": r[0], "sym": r[1], "turnover_rate": r[2]} for r in rows]
        pct_rows = db.execute(text("""
            SELECT sb.board AS board, k.trade_date AS d, AVG(k.pct_chg) AS avg_pct
            FROM kline_daily k JOIN stock_board sb ON sb.symbol = substr(k.ts_code,1,6)
            WHERE k.trade_date <= :d AND k.pct_chg IS NOT NULL
            GROUP BY sb.board, k.trade_date ORDER BY sb.board, k.trade_date
        """), {"d": d}).fetchall()
        series: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for b, dd, p in pct_rows:
            series[b].append((dd, float(p)))
        boards = compute_board_crowding(board_rows, series, float(market_avg) if market_avg is not None else None)
        crowded_boards = {b["board"] for b in boards if b["crowded"]}
        crowded_symbols = sorted({r["sym"] for r in board_rows if r["board"] in crowded_boards})
        return {"as_of": d, "enabled": bool(getattr(settings, "crowding_gate_enabled", False)),
                "market_avg_turnover": round(float(market_avg), 4) if market_avg is not None else None,
                "boards": boards, "crowded_boards": sorted(crowded_boards),
                "crowded_symbols": crowded_symbols}
    except Exception as exc:  # noqa: BLE001  只读诊断接口失败不阻断
        return {"as_of": None, "enabled": bool(getattr(settings, "crowding_gate_enabled", False)),
                "boards": [], "crowded_symbols": [], "error": repr(exc)[:200]}
    finally:
        if own:
            db.close()
