---
date: 2026-08-28
tags: [独立战法, 微龙, A杀反抽, 终极进化, 权重, 决策]
summary: 用户定位：微龙战法/A杀反抽是提示词定义的"独立战法"，不是正常选股策略，不参与终极进化。落实：INDEPENDENT_TACTICS={microdragon,rebound}——权重恒1.0、不进master提炼/权重下发/终极策略建议，evolution_skill标记"独立"。验证：get_strategy_weight 恒1.0，终极计划不含二者。与早盘宝/尾盘宝(独立功能有自身维度进化)相区分。
related: [evolution-philosophy, three-feature-positioning, two-level-arch]
---

# 独立战法：微龙/A杀反抽 不参与终极进化（决策）

## 背景（用户观点，2026-08-28）
- 微龙战法（市值漏斗+龙形态规则）与 A杀反抽（观察池）是**独特独立战法**，基于最开始提供的提示词主逻辑，不是"正常"选股策略。
- 进化应更多依据提示词主逻辑；**终极进化对这两个战法权重不要过高，甚至可以独立出去不参与终极进化**。
- 触发事件：round3 进化把 microdragon 判为"淘汰 0.3"（震荡环境 20 样本），污染终极策略建议/仪表盘展示。

## 核实
- microdragon_service/rebound 的选股输出**本就不读进化权重**（不调 get_strategy_weight）——被"淘汰"仅影响展示层（终极计划/仪表盘/炒股类型权重），但观感像战法被废，且与"进化增强而非放弃"理念冲突。

## 落实（2026-08-28 上线）
- `master_strategy_service.INDEPENDENT_TACTICS = {"microdragon", "rebound"}`：
  1. `get_strategy_weight` 对独立战法恒返 1.0（中性，不参与终极进化）；
  2. `run_evolution_round` 跳过独立战法的 master 提炼 + L1/L2 权重下发，并**清理残留权重行**；
  3. `get_ultimate_strategy_plan` 排除独立战法（终极策略建议不列）；
  4. `refine_skills` 对独立战法标记状态"独立"/权重 1.0（仅参考记录）。
- 清理：strategy_skill_weight 删 2 行、master_strategy 删 21 行、evolution_skill 2 行标记独立/1.0。
- 验证：`get_strategy_weight('microdragon'/'rebound')` = 1.0；`/evolution/ultimate-plan` 12 策略不含二者。

## 与"独立功能"（早盘宝/尾盘宝）的区别与标注
- 早盘宝/尾盘宝：独立功能，**有自身维度独立进化**（morning_dim 能力维度、tail 板块权重），`allow_elimination=False` 防整组淘汰；
- 微龙/A杀反抽：独立战法，**完全独立**（战法逻辑由提示词定义，进化不干预），权重恒 1.0。
- **整体层标注（2026-08-28 晚追加，用户确认）**：`INDEPENDENT_FUNCTIONS = {"morning", "tail"}`——早盘宝/尾盘宝的**整体层**（board='全部'）展示为"独立/1.0"，不参与终极进化淘汰判定（master 用通用池短期胜率对整体误判"淘汰"会污染终极策略建议/仪表盘）；其**维度层/板块层照常进化**（morning_dim 行、tail 板块行不变）。strategy_skill_weight/master_strategy/evolution_skill 三表同步标注，API 验证终极计划中 morning/tail 均为 独立/1.0。
- 后续若用户希望微龙也按自身维度（如 市值段/形态子类）独立进化，可仿 morning_dim 机制扩展（暂不主动做）。

## 遗留观察
- ~~morning 整体在震荡环境的"淘汰 0.3"权重行仍在 strategy_skill_weight（展示用）；选股侧已由 allow_elimination=False 保护~~ **已解决（整体层标注独立/1.0）**。
