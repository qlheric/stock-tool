---
date: 2026-08-27
tags: [早盘宝, 尾盘宝, 终极策略, 功能定位, 优化]
summary: 按用户强调的三功能定位落地优化：①尾盘宝独立化(allow_elimination=False不整组淘汰) ②终极策略复盘单独展示(短/中/长线分类+三档建仓+收益推算+进化状态) ③早盘宝市场级竞价信号+当天趋势研判(auction_signal/trend)。
related: [two-level-arch, evolution-philosophy, datasource-research]
---

# 三功能定位优化落地（2026-08-27）

## 用户强调的三功能定位
1. **早盘宝**：服务于总策略判断集合竞价动向和当天趋势。
2. **尾盘宝**：保证买入后未来能稳定上涨（胜率达标），短线/超短线，**尾盘宝单独板块的进化策略**。
3. **终极策略**：全体策略之上，复盘阶段单独展示（布局/建仓/分批/重仓）+ 收益推算 + 短期/中长期/长期分类，依托终极策略进化程度提高，用真实数据验证逼近"神级投资专家"。

## 调研差距（subagent）
- **尾盘宝**：进化挂在 master 对 "tail" 整体权重，`apply_evolution_weight` 默认 allow_elimination=True（可被整体淘汰）。胜率只按30天+综合分档，无独立达标闭环、无板块/风格单独进化、达标窗口只认3日。
- **终极策略**：复盘报告无"终极策略"独立板块；建仓仅两档(⭐建议建仓/轻仓试探)；无收益推算；长短周期分类已算出但复盘未提示；胜率验证=全体粗粒度 `_goal_progress`。
- **早盘宝**：独立竞价选股+自身维度自进化，返回 emotion/gate/stats，无市场级"竞价动向/当天趋势"判断给总策略。

## 落地（分阶段，本次完成第一阶段的①②③）
### A. 尾盘宝独立化（本次完成小改）
- `tail_service.apply_evolution_weight("tail", allow_elimination=False)` —— 尾盘宝不被 master 整体淘汰（对齐早盘宝）。
- **深度板块/维度进化依赖 8-28 两级架构**（tail_dim + 板块权重），8-28 后做。

### B. 终极策略复盘展示（本次完成）
- `master_strategy_service.get_ultimate_strategy_plan()`：读 strategy_skill_weight（策略级），按 horizon 分类（短/短波段/波段/长线），每策略给建仓档位（开始/分批/重仓，由状态/权重映射）+ 收益推算（3日胜率）+ 进化状态（距达标pt）。
- `review_push_service._ultimate_strategy_text()`：复盘文本【🛡 终极策略建议】板块。
- API `/evolution/ultimate-plan`。

### C. 早盘宝竞价信号 + 当天趋势（本次完成）
- `morning_service._auction_signal(spot)`：市场级竞价信号（高开/低开/涨停/跌停家数、平均量比、主力净流入合计）。
- `_auction_trend(sig)`：合成当天趋势研判（多/空/震荡 + 一句话 + 置信）。
- `run_morning_screen` 返回加 auction_signal/auction_trend（明早09:26新代码生成）。

## 待办（后续/8-28）
- 尾盘宝深度板块/维度独立进化（tail_dim 维度 + 概念/行业板块权重）—— 依赖 8-28 两级架构板块维度。
- 终极策略建仓建议的真实胜率验证闭环（建仓后是否真赚）。
- 早盘宝 auction_trend 接入总策略环境（market_environment 竞价子环境）。

## 验证
- ultimate-plan API 返回 horizons=4，策略分级正确（早盘宝稳定分批建仓）。
- auction_signal/trend 单测通过（明早早盘宝生效）。
- 服务健康（PID 30772），三改动已加载。

## 关键教训
- 三功能定位差异化明确：早盘宝=服务总策略竞价判断；尾盘宝=独立胜率进化(短线超短线)；终极策略=全体之上复盘展示+真实胜率验证。
- 复用已有数据整合（horizon分类/建仓逻辑/竞价快照），非全新搭建。
