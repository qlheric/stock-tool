"""终极策略四层数据探针：验证 ultimate_strategy_service 产出四层数据。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json

from app.services.ultimate_strategy_service import get_ultimate_strategy


def main():
    r = get_ultimate_strategy()
    d = r["decision"]
    p = r["portfolio"]
    e = r["execution"]
    print("=== 终极策略四层数据（实时）===\n")
    print(f"【① 决策层】{d['date']} 环境={d['env']} → {d['action']}（{d['position_level']}，scale={d['scale']}）")
    if d.get("reason"):
        print(f"   理由：{d['reason']}")
    print(f"\n【② 组合层】今日选股 {p['total_picks']} 只 / {p['strategy_count']} 个策略：")
    for s in p["strategies"][:8]:
        print(f"   {s['strategy_type']}: {s['count']} 只，均分 {s['avg_score']}")
    print(f"\n【③ 执行层】{e['count']} 只（含止损价 + 封板可成交性）：")
    for pk in e["picks"][:8]:
        limit = "可买" if pk["limit_ok"] is True else ("涨停封板" if pk["limit_ok"] is False else "无数据")
        print(f"   {pk['name']}({pk['symbol']}) 入场 {pk['entry_price']} 止损 {pk['stop_price']} "
              f"风险 {pk['risk_pct']}% 封板[{limit}]")
    print(f"\n【④ 验证层】见 dsh_quant_hybrid_strategy.py（3 年回测，方向占位）")


if __name__ == "__main__":
    main()
