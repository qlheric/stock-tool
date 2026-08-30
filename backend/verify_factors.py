# -*- coding: utf-8 -*-
"""验证新因子策略（临时）"""
import ast
ast.parse(open('app/services/screener_service.py', encoding='utf-8').read())
ast.parse(open('app/services/factor_service.py', encoding='utf-8').read())
print('语法 OK')

from app.services.screener_service import STRATEGIES, run_screener
print('策略列表:', list(STRATEGIES.keys()))

for sid in ['value_pick', 'quality_growth', 'momentum_mid']:
    try:
        r = run_screener(strategy_id=sid, limit=5)
        print(f"{sid}: 扫描{r['scanned']} 初选{r['preliminary_count']} 结果{len(r['results'])}")
        for item in r['results'][:3]:
            print('  ', item.get('symbol'), item.get('name'), '分', item.get('refine_score'))
    except Exception as e:
        print(f"{sid} 失败: {type(e).__name__} {str(e)[:120]}")

# 因子加载测试
from app.services.factor_service import load_fundamentals, factor_summary
fs = load_fundamentals(['000001.SZ', '600519.SH', '300750.SZ'])
for tc, f in fs.items():
    print(tc, '->', factor_summary(f))
