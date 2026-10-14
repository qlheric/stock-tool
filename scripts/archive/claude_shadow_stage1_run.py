"""影子通道 阶 1 首跑脚本（Claude · 2026-09-24）。

派单 `20260924-0008-dsh-claude-engine-shadow-wiring-stage1.md` §三：影子脚本**真跑一次**并落盘产物。
本脚本**只读生产库**（SQLite `mode=ro`）、**只调用不改** `app/quant/adapters/` 与生产 service，
产物写 `00-Inbox/Drafts/`，不写生产树。

数据流（r380 设计件 §3）：
    kline_daily（只读） --load_bundle--> KlineBundle
    strategy_evolution（只读） --signals_from_evolution--> {date: [Signal]}
    bundle + signals --run_hybrid(底 stop_pct=-0.05 钳死)--> HybridResult
    HybridResult --to_validation_payload--> 载荷（含账本恒等式核对）

用法（**必须** cwd=backend 且带 -X utf8）：
    cd G:\\workagent1\\stock-tool\\backend
    .\\.venv\\Scripts\\python.exe -X utf8 scripts\\claude_shadow_stage1_run.py
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

# ---- 直跑（不经包管理）时把 backend 根塞进 sys.path，使 `app.*` 可导入 ----
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# stderr 口径（门 `2026-09-20-r290-systemexit-stderr-scan-claude.py`）：本件有**字符串形态**
# `SystemExit(f"窗口 … 内无交易日 …")` ⇒ 拒绝消息必走 stderr，裸调下按本机 CP936 写出 ⇒ 乱码。
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from app.models.evolution import StrategyEvolution          # noqa: E402
from app.models.kline import KlineDaily                      # noqa: E402
from app.models.stock import StockBasic                      # noqa: E402
from app.quant.adapters.market_source import load_bundle     # noqa: E402
from app.quant.adapters.result_sink import to_validation_payload  # noqa: E402
from app.quant.adapters.signal_source import signals_from_evolution  # noqa: E402
from app.quant.hybrid import HybridConfig, run_hybrid        # noqa: E402

# ============================== 参数区 ==============================

DB_RO = "sqlite:///file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro&uri=true"
OUT_JSON = Path(r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts"
                r"\2026-09-24-claude-影子通道阶1-首跑产物.json")

START = "2026-08-14"          # 数据窗口下界（kline_daily 内真实存在的交易日）
END = "2026-09-23"            # 数据窗口上界（= 库内 kline_daily 最大日期）
REBAL = 5                     # 调仓节奏：每 5 个交易日一期（与 dsh_quant_direction_scan.REBAL 同口径）

# 影子期**钳死**的止损档（派单硬约束 6：禁 0.08 / 0.0 / -0.99）
STOP_PCT_PINNED = -0.05

# ==================================================================


def _ro_engine():
    """生产库只读引擎（`mode=ro`，任何写入都会被 SQLite 拒绝）。"""
    return create_engine(DB_RO, future=True)


def _trading_days(db) -> list[str]:
    """窗口内真实存在的交易日（来自 kline_daily，不是自造日历）。"""
    return [r[0] for r in db.execute(
        select(KlineDaily.trade_date).where(
            KlineDaily.trade_date >= START, KlineDaily.trade_date <= END
        ).distinct().order_by(KlineDaily.trade_date)
    ).all()]


def _env_map(days: list[str]) -> tuple[dict[str, str], dict]:
    """环境四态来源：**生产** `regime_service.get_market_state()`（只调只读查询，不改它）。

    ⚠ 权威源归属仍是 r380 §8 请示 1 的待裁项（另一套 = 离线 `dsh_quant_direction_scan.load_env`）。
    本脚本**显式记录用了哪一套**，避免「env 传空 ⇒ gate 静默不生效」那种无声失效。
    """
    from app.services.regime_service import get_market_state
    out: dict[str, str] = {}
    detail: dict[str, dict] = {}
    for d in days:
        r = get_market_state(d)
        st = r.get("state")
        detail[d] = {"state": st, "trade_date": r.get("trade_date"),
                     "reason": (r.get("reason") or "")[:120]}
        if st:
            out[d] = st
    return out, detail


def main() -> int:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    eng = _ro_engine()
    with Session(eng) as db:
        days = _trading_days(db)
        if not days:
            raise SystemExit(f"窗口 [{START}, {END}] 内无交易日 —— 拒绝产出空捆包")
        print(f"[数据窗口] {days[0]} .. {days[-1]}  交易日数 = {len(days)}")

        # ---- 调仓日：每 REBAL 个交易日一期，且当日**确有选股记录**（无信号的期不做空转期）----
        evo_days = {r[0] for r in db.execute(
            select(StrategyEvolution.trade_date).where(
                StrategyEvolution.trade_date >= START,
                StrategyEvolution.trade_date <= END,
            ).distinct()
        ).all()}
        rebal_all = [d for i, d in enumerate(days) if i % REBAL == 0]
        rebal_dates = [d for d in rebal_all if d in evo_days]
        dropped = [d for d in rebal_all if d not in evo_days]
        print(f"[调仓日] 命中 {len(rebal_dates)} 个: {rebal_dates}")
        print(f"[调仓日] 因当日无选股记录而剔除: {dropped}")

        # ---- 环境四态 ----
        env_map, env_detail = _env_map(days)
        print(f"[环境覆盖] {len(env_map)}/{len(days)} = {len(env_map) / len(days):.1%}")

        # ---- 标的域：`stock_basic` 成员 ∩ 窗口内有 K 线 ----
        # 必需的一步：`kline_daily` 里混有 4 个**指数**代码（000016/000300/000852/000905.SH），
        # 它们不在 `stock_basic` ⇒ 取不到 ST 档 ⇒ `load_bundle` 按契约条款 4 **必须 RAISE**。
        # 指数非可交易标的，故用适配层**显式子集**参数 `ts_codes` 把域收成「真股票」，
        # 并把被剔除的代码登记进产物（不静默丢）。
        name_by_code = dict(db.execute(select(StockBasic.ts_code, StockBasic.name)).all())
        win_codes = {r[0] for r in db.execute(
            select(KlineDaily.ts_code).where(
                KlineDaily.trade_date >= START, KlineDaily.trade_date <= END
            ).distinct()
        ).all()}
        dropped_codes = sorted(c for c in win_codes if c not in name_by_code)
        universe = sorted(c for c in win_codes if c in name_by_code)
        print(f"[标的域] 窗口内代码 {len(win_codes)} → 真股票 {len(universe)}；"
              f"剔除非股票代码 {len(dropped_codes)}: {dropped_codes}")

        # ---- K 线捆包（只读 DB → 引擎输入）----
        bundle = load_bundle(db, START, END, as_of=now, env_map=env_map,
                             ts_codes=universe)
        n_codes = len(bundle.close_map)
        n_rows = sum(len(v) for v in bundle.close_map.values())
        print(f"[捆包] 标的 {n_codes} 只 / K 线行 {n_rows} / as_of={bundle.as_of}")

        # ---- 选股记录 → 信号（每调仓日一份，date 用**选股日**）----
        signals_by_date = {}
        for d in rebal_dates:
            rows = list(db.execute(
                select(StrategyEvolution).where(StrategyEvolution.trade_date == d)
            ).scalars())
            sigs = signals_from_evolution(rows, d)
            signals_by_date[d] = sigs
            n_ab = sum(1 for s in sigs if getattr(s, "is_abstained", False))
            print(f"[信号] {d}: 记录 {len(rows)} 行 → 信号 {len(sigs)} 条"
                  f"（abstained {n_ab}）")

    # ---- 跑引擎（止损档钳死）----
    cfg = HybridConfig(stop_pct=STOP_PCT_PINNED)
    # 硬约束 6 的**运行期守卫**：禁止「把止损关掉」的档位混进影子基线
    assert cfg.stop_pct == STOP_PCT_PINNED == -0.05, f"止损档被改: {cfg.stop_pct}"
    assert cfg.stop_pct not in (-0.99, 0.08, 0.0), "越界止损档混入影子基线"
    print(f"[止损档] stop_pct={cfg.stop_pct}（钳死）; gate={cfg.gate}; "
          f"gate_envs={cfg.gate_envs}; initial_cash={cfg.initial_cash}")

    res = run_hybrid(bundle.dates, signals_by_date, bundle.close_map, bundle.preclose_map,
                     bundle.open_map, bundle.low_map, bundle.env_map, rebal_dates, cfg=cfg,
                     is_st_map=bundle.is_st_map)

    payload = to_validation_payload(res, bundle)
    payload["_shadow_meta"] = {
        "generated_at": now,
        "window": [START, END],
        "rebal_rule": f"每 {REBAL} 个交易日一期 ∩ 当日有选股记录",
        "rebal_dates": rebal_dates,
        "rebal_dropped_no_signal": dropped,
        "n_codes": n_codes,
        "excluded_non_stock_codes": dropped_codes,   # 指数代码（不在 stock_basic）
        "n_kline_rows": n_rows,
        "stop_pct": cfg.stop_pct,
        "stop_pct_pinned": True,
        "env_source": "app.services.regime_service.get_market_state（生产口径）",
        "env_authority_status": "未裁定（r380 §8 请示 1）—— 本跑仅登记所选用源",
        "env_detail_sample": {k: env_detail[k] for k in list(env_detail)[:5]},
        "db_uri": DB_RO,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 关键读数（全部来自本次真实执行）----
    li = payload["ledger_identity"]
    st = payload["stops"]
    print("=" * 62)
    print(f"[read] n_dates={payload['n_dates']} n_rebal={payload['n_rebal']} "
          f"n_gate_skip={payload['n_gate_skip']}")
    print(f"[read] equity_curve 长度={len(payload['equity_curve'])} "
          f"末端净值={payload['equity_curve'][-1]:.2f}")
    print(f"[read] ledger: checked={li['n_checked']} unverifiable={li['n_unverifiable']} "
          f"failed={li['n_failed']} ok={li['ok']}")
    print(f"[read] env_coverage={payload['env_coverage']}")
    print(f"[read] stops: n_stop={st['n_stop']} n_stop_blocked={st['n_stop_blocked']} "
          f"recorded={st['stop_errors_recorded']} truncated={st['truncated']} "
          f"reconcilable={st['reconcilable']}")
    print(f"[read] metrics={payload['metrics']}")
    for c in payload["cycles"]:
        print(f"[cycle] {c['date']} equity={c['equity']:.2f} cash={c['cash']:.2f} "
              f"orders={c['n_orders']} fills={c['n_fills']} skips={c['n_skips']}")
    for f in li["failed"]:
        print(f"[FAIL] {f}")
    for u in li["unverifiable"]:
        print(f"[unverifiable] {u['date']} 缺价票 {u['codes']}")
    for e in st["stop_errors"]:
        print(f"[stop_error] {e}")
    print(f"[write] {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
