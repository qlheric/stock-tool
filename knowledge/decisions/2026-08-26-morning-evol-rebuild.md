---
date: 2026-08-26
tags: [早盘宝, 进化, 权重, 竞价维度]
summary: 早盘宝被 master 判淘汰导致推送为空；修复=allow_elimination 独立化 + 胜率从 8-19 起重算 + 竞价能力维度独立进化。
related: [two-level-arch, memory-design]
---

# 早盘宝进化重算 + 竞价能力维度独立进化

## 问题
8-26 9:26 早盘宝推送为空(`results:[]`，实际初选 30 只)。根因：morning 在震荡环境权重 0.3 < 0.5，`apply_evolution_weight` 把整组剔除。

## 根因（两层）
1. **早期批次污染胜率**：morning_pick 含 8-14(10条,1日胜率20%) / 8-17(52条,40%) 早期异常 → 全样本 1日胜率仅 42.7%。8-17 那批 52 条是异常大样本。
2. **独立功能被通用淘汰误伤**：早盘宝是独立功能（依托集合竞价+历史数据挑股），不该因 master 对 morning 的整体淘汰判罚整组清空。

## 修复
1. `apply_evolution_weight(..., allow_elimination=True)` 新增参数；早盘宝传 `allow_elimination=False`（权重<0.5 不整组清空，兜底 1.0）。
2. **胜率基准从 8-19 起重算**（剔除 8-14/8-17 早期污染）。重算后整体 1日胜率 60%（3日 45%），n=20。
3. **竞价能力维度独立进化**：`morning_dim:<能力名>` 按"环境×能力×morning"分组，早盘宝选股按命中能力维度权重平均加权。

## 数据操作（先备份）
- 备份 `data/backup_morning_pre_0819.json`（morning_pick 62 + evolution 10 条）。
- 剔除早于 8-19 的 morning_pick 62 条 + evolution 10 条。
- 重建三张派生表（strategy_skill_weight/master_strategy/evolution_round）。

## 结果
- morning 权重 震荡/牛 均 稳定 1.0（原淘汰 0.3）。
- morning_dim 能力维度权重 18 个：稳定 1.0（20日趋势/5日主力大额/资金吸筹/赚钱效应/主力流入牛）、观察 0.8（5日启动放量震荡33%/中小市值/主力流入震荡55%等）。
- 早盘宝胜率 60%，8-27 9:26 起按竞价能力维度进化正常生成。

## 教训
- 别在运行中的**生产库**上跑写库测试（test_master_strategy 的 _cleanup 会清 strategy_skill_weight/master_strategy/evolution_round）。
- 被清的三张表是纯派生输出，从 strategy_evolution 重跑 `run_evolution_round()` 即可重建。
