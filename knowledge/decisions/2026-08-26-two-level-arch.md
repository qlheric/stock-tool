---
date: 2026-08-26
tags: [进化, 架构, 板块, 两级]
summary: 两级进化架构：L1 板块内按功能策略因子单独进化 → L2 总进化（全策略因子终极进化）。现状"板块×策略"已入 knowledge 层但下发被合并，需打通。**细化实施方案见 briefs/b18_two_level_evolution.md（2026-08-28 启动）**。
related: [morning-evol-rebuild, memory-design]
---

# 两级进化架构（板块内单独进化 → 总进化）

> 本文件为架构决策要点。**可执行的细化实施方案（表变更/回退链/函数级改造清单/测试/分阶段/风险回滚）见 `G:\workagent1\stock-tool\briefs\b18_two_level_evolution.md`**，2026-08-28 启动按 Phase 0→5 执行。

## 用户申明
所有板块根据不同功能依赖的策略因子不同，进行**板块内单独进化**；**总进化**在策略在所有板块进化的集合之上进行**终极进化**；总进化策略 = 全策略因子进化。最终目标 = 年盈利 80% 达标 / 60% 及格 / ≥50%，"少亏>选股"、"宁缺毋滥"。

## 现状审计结论
- master_strategy 已存"环境×板块×策略"（知识层），但 **run_evolution_round 第4步下发时被合并回"环境×策略"**——板块级权重不存在于 strategy_skill_weight。
- 选股加权只按 (env, stype) 读权重，**无板块参数**（screener/tail/watch/report）。
- morning `morning_dim:` 是**唯一完整闭环**的"按功能属性独立进化"范例（记录→分组→master→下发→选股加权）。
- industry 按板块 = **半闭环**（只到 master_strategy，未下发，run_industry_screener 不读权重）。
- 参数进化全局一套（无板块/环境，strategy_parameter 硬编码 environment="全部"）。
- **行业口径双源**：run_screener 用 StockBasic.industry，进化分组用 StockBoard.board —— 需统一（建议全用 StockBoard）。

## L1 板块内单独进化
- 统一口径用 StockBoard；分组 `(env, board, stype)`；下发按 `(env, board, stype)` 粒度（strategy_skill_weight 加 board 列，唯一约束改 `(environment, board, strategy_type)`）。
- 选股侧 `get_strategy_weight(env, stype, board)` / `apply_evolution_weight(..., board=...)` 加板块参数。
- **样本不足回退链**：板块权重 → 回退"全部"板块总权重 → 默认 1.0（与现有 get_strategy_weight 回退链天然兼容）。

## L2 总进化（终极）
- 在所有板块进化集合之上跨板块汇总 → 总权重（环境×策略，兜底+全局研判）。
- 参数进化分级：PARAM_GRID 扩策略 → 回放按板块过滤 → strategy_parameter 加板块维度。

## 改造动点（详见 briefs/b17_morning_evol_rebuild.md 第二节）
A 数据链（evolution_service 补 factors+泛化 _morning_dims+refine_skills 用 skill_key 承载板块）；B 中枢层（master_strategy 分组统一+第4步去合并+get_strategy_weight/apply_evolution_weight 加 board+StrategySkillWeight 加列）；C 选股侧（screener 读板块权重+run_industry_screener 补权重+tail/watch/report 传板块+统一口径）；D 参数进化；E 编排。

## 落地次序（分阶段可验证）
1. 统一行业口径（StockBoard）→ 2. 打通 L1（master_strategy 去合并+加列+回退链）→ 3. 选股侧接入板块权重 → 4. L2 总进化 → 5. 与记忆库融合。
