"""`HybridResult` → DB/API 载荷（阶 1）。设计依据：r380 设计件 §3.3。

**账本恒等式随载荷一起出**（硬门 D2）：每个 rebal 日 `equity == cash + Σ(qty × close)`。
理由：账本不诚实 ⇒ 后面所有数字无意义（判据必须钉在 I/O 差值上，不能只看「跑完了没」）。

**恒等式在本模块只对「无 ffill 日」成立** —— 停牌持仓在引擎里用 `last_close` 前值估值
（`hybrid._build_prices:88-92`），而捆包里的原始 `close` 是 `None`。此类日**不被静默放过**，
而是登记进 `identity_unverifiable`（缺价语义见 `contracts.KlineBundle` 契约条款 3）。
**刻意不在这里重写一遍 ffill** —— 那会让同一事实出现两处口径（`v1.8.71①`）。

🔴 **已知缺口（本轮实测上报）**：`n_stop_blocked` 只留计数 ＋ 前 20 条原因
（`hybrid.py:126-128` 截断），**非 rebal 日的止损被拒事件没有任何逐笔记录**，
且被拒日不产生 `CycleRecord` ⇒ **D2 后半句「`n_stop_blocked` 与逐笔 `skips` 对账」在当前
实现下不可核**。本模块改为透出可核的部分（计数 ＋ 截断标志）并显式标注不可核，
待阶 3 前补 `stop_events: list[dict]`。
"""

from __future__ import annotations

from app.quant import metrics as met
from app.quant.adapters.contracts import KlineBundle
from app.quant.hybrid import HybridResult

_REL_TOL = 1e-6  # 浮点相对容差（与设计件 D2 一致）


def _close_at(bundle: KlineBundle, code: str, date: str) -> float | None:
    return bundle.close_map.get(code, {}).get(date)


def check_ledger_identity(res: HybridResult, bundle: KlineBundle) -> dict:
    """逐 rebal 日核对 `equity == cash + Σ(qty × close)`。

    返回 `{"checked": [...], "unverifiable": [...], "failed": [...]}`：
      - `checked`      ：已核且通过的日（含 `gap` = 左式 − 右式，用于观察量级）；
      - `unverifiable` ：持仓里有票当日**无原始收盘价**（停牌 ffill 估值）⇒ 不判、只登记；
      - `failed`       ：超容差 ⇒ **账本不诚实**，调用方必须据此拒绝切链（不得吞掉）。
    """
    checked, unverifiable, failed = [], [], []
    for rec in res.cycles:
        holds = getattr(rec, "positions", {}) or {}
        missing = [c for c in holds if _close_at(bundle, c, rec.date) is None]
        if missing:
            unverifiable.append({"date": rec.date, "reason": "持仓无原始收盘价（停牌 ffill）",
                                 "codes": sorted(missing)})
            continue
        mkt = sum(qty * float(_close_at(bundle, c, rec.date)) for c, qty in holds.items())
        rhs = float(rec.cash) + mkt
        gap = float(rec.equity) - rhs
        item = {"date": rec.date, "equity": float(rec.equity), "cash": float(rec.cash),
                "market_value": mkt, "gap": gap}
        if abs(gap) <= _REL_TOL * max(1.0, abs(rhs)):
            checked.append(item)
        else:
            failed.append(item)
    return {"checked": checked, "unverifiable": unverifiable, "failed": failed}


def stop_counter_report(res: HybridResult) -> dict:
    """止损计数器 ＋ **截断**透出（截断也是口径，`v1.8.72④`）。

    `reconcilable=False` 表示当前实现下无法与逐笔对账（见模块 docstring 的已知缺口）。
    """
    recorded = len(res.stop_errors)
    return {
        "n_stop": res.n_stop,
        "n_stop_blocked": res.n_stop_blocked,
        "stop_errors_recorded": recorded,
        "truncated": res.n_stop_blocked > recorded,   # 上限 20 条 ⇒ 超了就是截断
        "reconcilable": False,                        # 非 rebal 日无 CycleRecord + 无逐笔事件
        "stop_errors": list(res.stop_errors),
    }


def to_validation_payload(res: HybridResult, bundle: KlineBundle) -> dict:
    """`HybridResult` → ④ 验证层 API 载荷（取代「只读冻结 JSON」的 `get_validation`）。

    **`as_of` 与数据区间随载荷透出**（`v1.8.72⑤` 面板级数据日期）：只报「新鲜不新鲜」
    量不到「这块是谁的数据」——屏上必须能看出这条曲线是哪天的快照算出来的。
    """
    ident = check_ledger_identity(res, bundle)
    stops = stop_counter_report(res)
    env_dates = [d for d in bundle.dates if bundle.env_map.get(d)]
    return {
        "as_of": bundle.as_of,                       # 数据就绪刻（契约条款 2）
        "data_range": [bundle.dates[0], bundle.dates[-1]] if bundle.dates else None,
        "n_dates": len(bundle.dates),
        # 环境覆盖度：**两套环境算法未裁定**（见 market_source docstring）⇒ 先透出覆盖率，
        # 避免「env 传空 ⇒ gate 静默不生效」这种无声失效（v1.8.79 家族）。
        "env_coverage": {"covered": len(env_dates), "total": len(bundle.dates),
                         "complete": len(env_dates) == len(bundle.dates)},
        "metrics": met.compute_metrics(res.equity_curve) if res.equity_curve else {},
        "equity_curve": list(res.equity_curve),
        "n_rebal": res.n_rebal,
        "n_gate_skip": res.n_gate_skip,
        "ledger_identity": {
            "n_checked": len(ident["checked"]),
            "n_unverifiable": len(ident["unverifiable"]),
            "n_failed": len(ident["failed"]),
            "ok": not ident["failed"],
            "failed": ident["failed"],
            "unverifiable": ident["unverifiable"],
        },
        "stops": stops,
        "cycles": [
            {"date": r.date, "equity": float(r.equity), "cash": float(r.cash),
             "n_orders": len(getattr(r, "orders", []) or []),
             "n_fills": len(getattr(r, "fills", []) or []),
             "n_skips": len(getattr(r, "skips", []) or [])}
            for r in res.cycles
        ],
    }
