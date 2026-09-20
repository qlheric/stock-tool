# -*- coding: utf-8 -*-
"""验证新闻排雷策略（临时）

收口口径（2026-09-17 单 `20260917-0615` 裁定②）：**逐条接住 + 理由行** ——
任何一步失败只打一行 `跳过 <label>：<理由>` 并继续，禁止单点失败打崩整脚本
（同族教训：try 写在循环外 ⇒ 首条异常即截断整组）。文案与生产调用方同一套。
"""
from app.services.screener_service import run_screener

for sid in ['value_pick', 'quality_growth', 'bottom_reversal']:
    try:
        r = run_screener(strategy_id=sid, limit=3)
    except Exception as e:  # noqa: BLE001 —— 单条失败不影响其余策略
        print(f"跳过 {sid}：{type(e).__name__} {str(e)[:120]}")
        continue
    print(f"{sid}: 初选{r['preliminary_count']} 结果{len(r['results'])}")
    for it in r['results'][:2]:
        print('  ', it.get('symbol'), it.get('name'), '分', it.get('refine_score'))
