"""`_env_series` 窗口自适应：修复前后**数值一致性** + **耗时对照**（派单 20260912-0845）

用法（在 `backend/` 目录下跑，保证 `app.*` 可导入）：
    ./.venv/Scripts/python.exe -X utf8 ../scripts/env_series_window_compare.py

做什么：
  1. 加载**改动前原件**（`backups/env_series_window_20260912/line_progress_v2.py`）与
     **当前实现**，各跑一次 `line_progress_v2()`，逐格对比 `env_matrix` + `env` 关键字段；
  2. 单独计时「现窗（固定 260 交易日）vs 自适应窗」的取数 + 滚动分位耗时。

只读：全程 SELECT，不写生产库（生产写入仍归 SQLite 生产路径，本脚本不参与）。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # stock-tool/
BACKUP = ROOT / "backups/env_series_window_20260912/line_progress_v2.py"

# 脚本可能在任意 cwd 下被调起，显式把 backend/ 注入 sys.path，保证 `app.*` 可导入
sys.path.insert(0, str(ROOT / "backend"))


def _load_module(path: Path, name: str):
    """按文件路径加载模块（绕过包路径，用于取"改动前原件"）。"""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _snapshot(mod) -> tuple[dict, float]:
    """跑一次 line_progress_v2()，返回 (结果, 耗时 ms)。"""
    t0 = time.perf_counter()
    out = mod.line_progress_v2()
    return out, (time.perf_counter() - t0) * 1000.0


def main() -> int:
    old = _load_module(BACKUP, "lp_v2_old")
    import app.services.line_progress_v2 as new

    print("=" * 78)
    print("【一】修复前 vs 修复后：line_progress_v2() 全量输出对比（只读生产库）")
    print("=" * 78)
    out_old, ms_old = _snapshot(old)
    out_new, ms_new = _snapshot(new)
    print(f"耗时：修复前 {ms_old:.0f} ms | 修复后 {ms_new:.0f} ms "
          f"（差 {ms_new - ms_old:+.0f} ms，{(ms_new / ms_old - 1) * 100:+.1f}%）")

    # ── env_matrix 逐格对比 ──
    def _key(cell):
        return (cell["line"], cell["env_state"])

    m_old = {_key(c): c for c in out_old["env_matrix"]}
    m_new = {_key(c): c for c in out_new["env_matrix"]}
    assert set(m_old) == set(m_new), "env_matrix 格子集合不一致"
    diffs = [
        (k, m_old[k], m_new[k])
        for k in sorted(m_old)
        if json.dumps(m_old[k], sort_keys=True, ensure_ascii=False)
        != json.dumps(m_new[k], sort_keys=True, ensure_ascii=False)
    ]
    print(f"\nenv_matrix 格子数：{len(m_new)}；**数值不一致格数 = {len(diffs)}**")
    for k, a, b in diffs:
        print(f"  ✗ {k}: 修复前={a} 修复后={b}")
    if not diffs:
        print("  ✓ 全部逐格一致（修复未改变任何数值口径）")

    # ── env 关键字段对比（新字段单列）──
    print("\nenv 字段对比：")
    for k in sorted(set(out_old["env"]) | set(out_new["env"])):
        a, b = out_old["env"].get(k, "<缺>"), out_new["env"].get(k, "<缺>")
        flag = "=" if a == b else "Δ"
        print(f"  {flag} {k}: 前={a} | 后={b}")

    # ── lines 对比 ──
    same_lines = json.dumps(out_old["lines"], sort_keys=True, ensure_ascii=False) == \
        json.dumps(out_new["lines"], sort_keys=True, ensure_ascii=False)
    print(f"\nlines 三线结果：{'✓ 完全一致' if same_lines else '✗ 有差异'}")

    # ── 【二】逐日四态差异诊断（samples 变化必须能解释，不许含糊过去）──
    print("\n" + "=" * 78)
    print("【二】逐日四态：修复前 vs 修复后（诊断 samples 差异的成因）")
    print("=" * 78)
    from app.services.regime_service import (
        _load_recent_stats,
        adaptive_window_start,
        rolling_regime_series,
    )

    start = adaptive_window_start()
    print(f"自适应下界 adaptive_window_start() = {start}\n")
    s_fixed = _load_recent_stats()
    s_adapt = _load_recent_stats(start_date=start)
    ser_fixed = rolling_regime_series(s_fixed)
    ser_adapt = rolling_regime_series(s_adapt)

    d_fixed = {r["trade_date"]: r for r in ser_fixed}
    d_adapt = {r["trade_date"]: r for r in ser_adapt}
    only_adapt = sorted(set(d_adapt) - set(d_fixed))
    common = sorted(set(d_fixed) & set(d_adapt))
    changed = [(k, d_fixed[k]["state"], d_adapt[k]["state"])
               for k in common if d_fixed[k]["state"] != d_adapt[k]["state"]]
    print(f"新口径多出的交易日：{len(only_adapt)} 天（{only_adapt[0]} ~ {only_adapt[-1]}）")
    only_none = [c for c in changed if c[1] is None]
    real_change = [c for c in changed if c[1] is not None]
    print(f"两口径**共有**日期中四态判定不同的天数 = **{len(changed)}**")
    print(f"  ① 「None(样本不足) → 有状态」= {len(only_none)} 天（纯覆盖改善，窗口跨过 min_periods=60）")
    print(f"  ② 「有状态 → 另一个有状态」= {len(real_change)} 天"
          f"（下界抬高砍短了历史 ⇒ 分位被截断算偏；下界放低后分位更准）")
    for k, a, b in real_change:
        print(f"  Δ {k}: {a} → {b}"
              f"（窗口 {d_fixed[k]['window_n']}→{d_adapt[k]['window_n']} 天,"
              f" p25 {d_fixed[k]['p25']}→{d_adapt[k]['p25']},"
              f" p75 {d_fixed[k]['p75']}→{d_adapt[k]['p75']}）")

    # ── 【三】取数层耗时：重复 5 次取中位数（单次受页缓存影响，不可信）──
    print("\n" + "=" * 78)
    print("【三】耗时对照（各重复 5 次取中位数；单次测量受 SQLite 页缓存干扰不可信）")
    print("=" * 78)
    import statistics

    def _bench(fn, n=5):
        xs = []
        for _ in range(n):
            t0 = time.perf_counter()
            fn()
            xs.append((time.perf_counter() - t0) * 1000.0)
        return statistics.median(xs)

    ms_fixed = _bench(lambda: rolling_regime_series(_load_recent_stats()))
    ms_adapt = _bench(lambda: rolling_regime_series(_load_recent_stats(start_date=start)))
    print(f"{'口径':<16}{'交易日数':>8}{'中位耗时 ms':>14}")
    print(f"{'现窗(260)':<16}{len(s_fixed):>8}{ms_fixed:>14.0f}")
    print(f"{'自适应窗':<16}{len(s_adapt):>8}{ms_adapt:>14.0f}")
    print(f"\n差额：多读 {len(s_adapt) - len(s_fixed)} 个交易日，"
          f"中位耗时 {ms_adapt - ms_fixed:+.0f} ms（{(ms_adapt / ms_fixed - 1) * 100:+.1f}%）")

    # ── 【四】覆盖自检结论 ──
    print("\n" + "=" * 78)
    print("【四】覆盖自检（新实现下发字段）")
    print("=" * 78)
    env = out_new["env"]
    for k in ("window_start", "window_days", "unmatched_total", "coverage_ok", "coverage_note"):
        print(f"  {k}: {env.get(k)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
