---
date: 2026-08-26
tags: [screener, 行业口径, 空值, StockBoard, 排障]
summary: run_screener 用 StockBasic.industry(全为空)导致选股结果 industry 空值,且与进化分组(StockBoard)口径不一致。已修为用 StockBoard 口径。
status: 已修复(空值部分)；双核口径不一致留待 8-28 20:30 随两级架构一起改。
related: [two-level-arch]
---

# run_screener 行业空值 + 口径不一致

## 现象
选股结果 `industry` 为空（StockBasic.industry 未填充）。审计发现 StockBasic.industry 对全部活跃股都为空（000001-000010 均为 ''），实际行业数据全靠 StockBoard。

## 根因
`run_screener` 结果用 `stock.industry`（StockBasic 口径，空），而进化分组 `run_evolution_round` 用 StockBoard.board（新浪/巨潮/东财）。**双源不一**：选股产出空 industry，板块级进化会分裂/缺失。

## 修复（已做，2026-08-26）
`screener_service.run_screener`：批量加载 `board_map`（symbol→board，一次查 StockBoard），结果 `industry = board_map.get(stock.symbol, stock.industry or "")`。
- 验证：000001 平安银行 industry 由 '' → '金融行业'（非空，StockBoard 口径）。
- 服务已重启（PID 42568）加载。

## 遗留（8-28 20:30 与两级架构一起改）
1. **双核口径不一致**：`refine_skills`（evolution_skill）与 `run_evolution_round`（strategy_skill_weight）对同一策略评估标准不同——refine_skills 用 pct_3d 判强化（morning 震荡3日胜率60%→强化1.3），run_evolution_round 用 pct_1d 判稳定（→1.0），两表给出不同权重。需统一字段口径。
2. 行业口径：已验证全用 StockBoard（本次修复 + b18 Phase 0 规划），run_industry_screener 也要补权重读取（现在完全不读）。

## 关联
- b18_two_level_evolution.md Phase 0（统一口径）+ Phase 1（中枢层）
- decisions/2026-08-26-two-level-arch.md
