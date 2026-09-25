"""生成终极策略验证层缓存（混合动态策略 3 年回测）—— 供 API 只读。

回测慢（加载 3 年数据 + 逐日循环），故预计算落 `data/ultimate_validation.json`；
`ultimate_strategy_service.get_validation()` 只读该文件。

口径（方向代理回测，非真实选股；涨停封板建模；环境闸门 strict）：
  - 反转（ret20 低值端）+ 闸门：方向扫描最优（2026-09-22）
  - 低量能（turn_proxy 低值端）+ 闸门：当前生产方向（对照）

用法：python dsh_build_ultimate_validation.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json

from app.core.config import DATA_DIR

from dsh_quant_direction_scan import load_env, load_factors, pick_by_factor, run_direction

REBAL = 5


def main():
    k = load_factors()
    env_map = load_env(k)
    dates = sorted(k["trade_date"].unique())
    rebal_dates = dates[60::REBAL]

    out = {
        "as_of": dates[-1],
        "note": "方向代理回测（非真实选股）；涨停封板建模；环境闸门 strict（退潮+冰点空仓）；无止损",
        "configs": [],
    }
    # 三方向预选股（反转 / 低量能 / 动态因子组合 [AlphaForge 简化版]）
    from dsh_quant_direction_scan import dynamic_factor_combo

    directions = {
        "反转+闸门": pick_by_factor(k, rebal_dates, "ret20", high=False),
        "低量能+闸门": pick_by_factor(k, rebal_dates, "turn_proxy", high=False),
        "动态组合top3+闸门": dynamic_factor_combo(
            k, rebal_dates, ["ret20", "turn_proxy", "vol20", "amt_rel"], top_n=3),
    }
    for label, picks in directions.items():
        r = run_direction(k, picks, label, gate="strict", stop_pct=-0.99, env_map=env_map)
        curve = r["curve"] or []
        out["configs"].append({
            "name": label,
            "total": round(r["total"], 4) if r["total"] is not None else None,
            "annual": round(r["annual"], 4) if r["annual"] is not None else None,
            "mdd": round(r["mdd"], 4),
            "sharpe": round(r["sharpe"], 3) if r["sharpe"] is not None else None,
            "n_rebal": r["n_rebal"],
            "n_gate": r["n_gate"],
            # 净值曲线（相对初始 1.0，便于前端画图）
            "curve": [round(x / 1_000_000.0, 4) for x in curve],
        })
        print(f"{label}: 累计 {r['total']*100:+.1f}% / 回撤 {r['mdd']*100:.1f}% / 夏普 {r['sharpe']}")

    p = DATA_DIR / "ultimate_validation.json"
    with p.open("w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n✅ 已落 {p}（{len(out['configs'])} 个配置）")


if __name__ == "__main__":
    main()
