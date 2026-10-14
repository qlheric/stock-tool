"""微龙 `base` 口径 B1 灰度对照（**只读**）—— 派单 `20260912-1210` §一.4 灰度纪律。

对照同一批历史选股日、同一批 K 线，只换 `_backfill` 的 `base` 取值口径：

    改前（old）：`base = p.close or krows[0].pre_close`      —— p.close = **选股时刻实时快照价**
    改后（new）：`base = sel_close or p.close or pre_close`  —— sel_close = `kline_daily` **选股日收盘**

## 判据（不算"看起来变了"）

1. **L1 逐行**：每行 `max_5d_old` vs `max_5d_new`，按 `|Δ|` 分档（0.5 / 2.0 pp）。
2. **L2 汇总**：变号行数、均值/中位/极值、方向分布（改后系统性偏高还是偏低）。
3. **L3 交叉**：`max_5d_new` 与**库内在存值**比对 —— 用来确认「库内现值是哪一版写的」，
   不靠读代码猜（同 `caliber_change_attribution.py` 的留档反推思路）。
4. **L4 三线隔离**：`pct_1d/3d/5d` 走 `Π(1+pct_chg/100)`、**不经 base** ⇒ 改前改后逐位相等；
   并给「dragon_pick.max_5d 的下游消费者清单」实测（Grep 证据：API 层 / 前端 / 进化线）。

## 用法

    .venv/Scripts/python.exe -m scripts.claude_b1_gray_20260912 [db_path]

⚠️ 只读（`mode=ro`）：全程零 UPDATE/INSERT/DELETE，不动生产数据、不改生产代码。
"""
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = str(ROOT / "data" / "stock_tool.db")
DEFAULT_OUT = str(ROOT / "data" / "reports" / "b1_gray_20260912.json")

# 分档阈值（pp）—— 与派单 §四 报告口径一致
BANDS = (0.5, 2.0)


def pick_base(p_close, sel_close, next_pre_close):
    """base 选取口径（**两版并列**，供对照；本身纯函数、可单测）。

    old = 快照优先；new = K 线选股日收盘优先（派单 §一.1②，范式同 tail_service.py:866-874）。
    """
    base_old = p_close or next_pre_close or 0
    base_new = sel_close or p_close or next_pre_close or 0
    return base_old, base_new


def max_5d(highs, base):
    """5 日内最高涨幅%（满 5 个交易日才统计；base 无效返回 None）。"""
    if base <= 0 or len(highs) < 5:
        return None
    top = max(highs[:5])
    return round((top / base - 1) * 100, 2)


def _day_ratio(pct_chg, close, pre_close):
    if pct_chg is not None:
        return pct_chg / 100.0
    if close and pre_close:
        return close / pre_close - 1.0
    return None


def forward_pct(krows, n):
    """Π(1+pct_chg/100) 逐日累乘（与 app/services/forward_return.py 同口径的只读副本）。

    刻意**不 import 应用模块**：本脚本要能在不加载 app 配置（不碰 SCHEDULER/生产库会话）的
    前提下跑，避免「只读核查脚本意外拉起生产写路径」。
    """
    if n <= 0 or len(krows) < n:
        return None
    cp = 1.0
    for k in krows[:n]:
        r = _day_ratio(k["pct_chg"], k["close"], k["pre_close"])
        if r is None:
            return None
        cp *= 1.0 + r
    return round((cp - 1.0) * 100, 2)


def _self_check() -> None:
    """最小自检（无框架）：base 选取两版 + 分档 + 真实除权点。"""
    # 快照价 8.35 vs 选股日收盘 8.62（id=4 真实案例）⇒ 两版 base 必须不同
    assert pick_base(8.35, 8.62, 8.30) == (8.35, 8.62)
    # 无 K 线选股日行 ⇒ new 退化回快照（与 old 等价，不引入新行为）
    assert pick_base(8.35, None, 8.30) == (8.35, 8.35)
    # 快照缺失 ⇒ 两版都退 next_pre_close
    assert pick_base(None, None, 8.30) == (8.30, 8.30)
    # 全缺 ⇒ 0（调用方据此 continue）
    assert pick_base(None, None, None) == (0, 0)
    # max_5d 窗口未满不写
    assert max_5d([1, 2, 3, 4], 10) is None
    assert max_5d([10, 12, 11, 10, 9], 10) == 20.0
    # 真实除权点：旧 close 比值 -29.02% 是假暴跌，Π 口径 = -1.27%
    kd = [
        {"close": 38.80, "pct_chg": -1.2723, "pre_close": 39.30},
    ]
    assert forward_pct(kd, 1) == -1.27
    assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02
    # 逐日累乘而非端点
    kd2 = [
        {"close": 0, "pct_chg": 10.0, "pre_close": None},
        {"close": 0, "pct_chg": -10.0, "pre_close": None},
    ]
    assert forward_pct(kd2, 2) == -1.0  # 1.1 × 0.9 = 0.99 ⇒ -1.00%，非「涨跌相抵归零」


def band_of(delta: float) -> str:
    d = abs(delta)
    if d < BANDS[0]:
        return "<0.5pp"
    if d < BANDS[1]:
        return "0.5-2pp"
    return ">=2pp"


def main() -> int:
    if "--self-check" in sys.argv:
        _self_check()
        print("B1 灰度对照脚本 self-check OK")
        return 0

    db = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)  # 🔒 只读
    con.row_factory = sqlite3.Row
    print(f"db: {db}（mode=ro 只读）")

    rows = con.execute(
        "SELECT id, pick_date, ts_code, symbol, name, close, pct_1d, pct_3d, pct_5d, max_5d"
        " FROM dragon_pick ORDER BY pick_date ASC, ts_code ASC"
    ).fetchall()
    print(f"dragon_pick 总行数: {len(rows)}")

    today = con.execute("SELECT date('now','localtime')").fetchone()[0]

    detail, skipped = [], {"未到回填日": 0, "无后续K线": 0, "base无效": 0}
    pct_mismatch = {"pct_1d": 0, "pct_3d": 0, "pct_5d": 0}
    pct_deltas = {k: [] for k in ("pct_1d", "pct_3d", "pct_5d")}

    for r in rows:
        if r["pick_date"] >= today:
            skipped["未到回填日"] += 1
            continue
        krows = con.execute(
            "SELECT trade_date, high, close, pre_close, pct_chg FROM kline_daily"
            " WHERE ts_code=? AND trade_date>? ORDER BY trade_date ASC LIMIT 10",
            (r["ts_code"], r["pick_date"]),
        ).fetchall()
        if not krows:
            skipped["无后续K线"] += 1
            continue
        sel = con.execute(
            "SELECT close FROM kline_daily WHERE ts_code=? AND trade_date=?",
            (r["ts_code"], r["pick_date"]),
        ).fetchone()
        sel_close = sel["close"] if sel else None

        base_old, base_new = pick_base(r["close"], sel_close, krows[0]["pre_close"])
        if base_old <= 0 and base_new <= 0:
            skipped["base无效"] += 1
            continue
        highs = [k["high"] for k in krows if k["high"]]
        m_old = max_5d(highs, base_old)
        m_new = max_5d(highs, base_new)

        # L4：Π 口径的 pct_*（不经 base）—— 与库内存值逐位比
        for n, col in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
            v = forward_pct(krows, n)
            stored = r[col]
            if v is not None and stored is not None:
                pct_deltas[col].append(abs(v - stored))
                if abs(v - stored) > 0.005:
                    pct_mismatch[col] += 1

        detail.append(
            {
                "id": r["id"],
                "pick_date": r["pick_date"],
                "ts_code": r["ts_code"],
                "name": r["name"],
                "close_snapshot": r["close"],
                "sel_close_kline": sel_close,
                "base_old": base_old,
                "base_new": base_new,
                "base_differs": base_old != base_new,
                "max_5d_old": m_old,
                "max_5d_new": m_new,
                "max_5d_stored": r["max_5d"],
                "delta_pp": (round(m_new - m_old, 2) if m_old is not None and m_new is not None else None),
            }
        )

    # ---- L1/L2 汇总 ----
    both = [d for d in detail if d["delta_pp"] is not None]
    base_moved = [d for d in detail if d["base_differs"]]
    deltas = [d["delta_pp"] for d in both]
    bands = Counter(band_of(d) for d in deltas)
    direction = Counter("改后更高" if d > 0 else ("改后更低" if d < 0 else "完全相等") for d in deltas)
    stored_match_new = sum(1 for d in both if d["max_5d_stored"] is not None and abs(d["max_5d_stored"] - d["max_5d_new"]) <= 0.005)
    stored_match_old = sum(1 for d in both if d["max_5d_stored"] is not None and abs(d["max_5d_stored"] - d["max_5d_old"]) <= 0.005)

    report = {
        "db": db,
        "generated_at": con.execute("SELECT datetime('now','localtime')").fetchone()[0],
        "rows_total": len(rows),
        "rows_compared": len(both),
        "skipped": skipped,
        "base_moved_rows": len(base_moved),
        "max_5d": {
            "n": len(deltas),
            "bands": dict(bands),
            "direction": dict(direction),
            "delta_mean_pp": round(sum(deltas) / len(deltas), 4) if deltas else None,
            "delta_median_pp": sorted(deltas)[len(deltas) // 2] if deltas else None,
            "delta_absmax_pp": max((abs(d) for d in deltas), default=None),
            "delta_min_pp": min(deltas) if deltas else None,
            "delta_max_pp": max(deltas) if deltas else None,
        },
        "L3_stored_vs_new_match": stored_match_new,
        "L3_stored_vs_old_match": stored_match_old,
        "L4_pct_mismatch_rows": pct_mismatch,
        "L4_pct_absmax_delta": {k: (max(v) if v else None) for k, v in pct_deltas.items()},
        "detail": detail,
    }

    out = Path(DEFAULT_OUT)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 控制台 ----
    print(f"参与对照: {len(both)} 行（跳过 {skipped}）")
    print(f"base 真的变了的行: {len(base_moved)} / {len(detail)}")
    if deltas:
        m = report["max_5d"]
        print(f"max_5d Δpp: 均值 {m['delta_mean_pp']} / 中位 {m['delta_median_pp']}"
              f" / 极值 [{m['delta_min_pp']}, {m['delta_max_pp']}]")
        print(f"分档: {dict(bands)}  方向: {dict(direction)}")
    print(f"L3 库内存值 == 改后算值: {stored_match_new} 行；== 改前算值: {stored_match_old} 行")
    print(f"L4 pct_* 超差行数: {pct_mismatch}；最大 |Δ|: {report['L4_pct_absmax_delta']}")
    print(f"→ {out}（{out.stat().st_size} B）")

    # 不变量：Π 口径下 pct_* 与 base 无关 ⇒ 库内值与复算值必须逐位一致（容差半个最小单位）
    assert all(v <= 0.005 for vv in pct_deltas.values() for v in vv), "L4 失败：pct_* 出现超差 ⇒ Π 口径被污染"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
