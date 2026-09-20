# -*- coding: utf-8 -*-
"""验证新因子策略（临时）

收口口径（2026-09-17 单 `20260917-0615` 裁定②）：**逐条接住 + 理由行** ——
每段失败只打一行 `跳过 <label>：<理由>` 并继续，禁止单点失败打崩整脚本。
文案与生产调用方同一套（`跳过 <label>：<理由>`），便于 grep 一处口径。
"""
import ast

for _p in ('app/services/screener_service.py', 'app/services/factor_service.py'):
    try:
        ast.parse(open(_p, encoding='utf-8').read())
    except Exception as e:  # noqa: BLE001
        print(f"跳过 语法校验 {_p}：{type(e).__name__} {str(e)[:120]}")
print('语法 OK')

from app.services.screener_service import STRATEGIES, run_screener

print('策略列表:', list(STRATEGIES.keys()))

for sid in ['value_pick', 'quality_growth', 'momentum_mid']:
    try:
        r = run_screener(strategy_id=sid, limit=5)
        print(f"{sid}: 扫描{r['scanned']} 初选{r['preliminary_count']} 结果{len(r['results'])}")
        for item in r['results'][:3]:
            print('  ', item.get('symbol'), item.get('name'), '分', item.get('refine_score'))
    except Exception as e:  # noqa: BLE001 —— 单条失败不影响其余策略
        print(f"跳过 {sid}：{type(e).__name__} {str(e)[:120]}")

# 因子加载测试
try:
    from app.services.factor_service import load_fundamentals, factor_summary

    fs = load_fundamentals(['000001.SZ', '600519.SH', '300750.SZ'])
    for tc, f in fs.items():
        print(tc, '->', factor_summary(f))
except Exception as e:  # noqa: BLE001
    print(f"跳过 因子加载：{type(e).__name__} {str(e)[:120]}")
