# -*- coding: utf-8 -*-
"""验证终极策略建议的板块级达标组合"""
from app.services.master_strategy_service import get_ultimate_strategy_plan

plan = get_ultimate_strategy_plan()
total_q = sum(len(it.get("qualifiers") or []) for h in plan["horizons"] for it in h["items"])
print("策略数:", sum(len(h["items"]) for h in plan["horizons"]), "| 达标板块组合总数:", total_q)
for h in plan["horizons"]:
    for it in h["items"]:
        if it.get("qualifiers"):
            print(
                f"  {it['strategy_type']} ({it['status']}/{it['weight']}): "
                + "; ".join(f"{q['board']}={q['status']}胜率{q['win_rate_3d']}% n={q['sample_count']}"
                            for q in it["qualifiers"][:3])
            )
