# -*- coding: utf-8 -*-
"""验证新闻排雷策略（临时）"""
from app.services.screener_service import run_screener

for sid in ['value_pick', 'quality_growth', 'bottom_reversal']:
    r = run_screener(strategy_id=sid, limit=3)
    print(f"{sid}: 初选{r['preliminary_count']} 结果{len(r['results'])}")
    for it in r['results'][:2]:
        print('  ', it.get('symbol'), it.get('name'), '分', it.get('refine_score'))
