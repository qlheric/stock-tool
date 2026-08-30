---
date: 2026-08-28
tags: [两级架构, 启动, b19, L1, L2, 进化, 双核, 三功能]
summary: b19 两级架构+三功能深度启动执行记录（20:30-21:30）：Phase 0-4 + 双核统一完成上线并验证；D6 ③(早盘宝竞价子环境)完成；概念板块 bug 修复；21:00 daily_check 新守卫+重排首次实战验证通过。遗留：Phase 4 按板块回放、Phase 5 pytest、D3 industry 权重、D6 ①②、watchdog 调度器活性(D7)——已登记 schedule.md。
related: [two-level-arch, three-feature-positioning, scheduler-stall, monitoring-findings]
---

# b19 两级架构启动执行记录（2026-08-28 20:30-21:30）

## 完成并上线（重启多次部署）

| 项 | 内容 | 验证 |
|---|---|---|
| Phase 0 | screener 用 StockBoard（board_map 已生效）；概念覆盖 504/504 | ✅ |
| Phase 1 | ①模型 StrategySkillWeight 加 board 列 + 唯一约束(env,board,stype) ②迁移脚本重建表(34行→board='全部'，备份至 backups/) ③第4步下发改 L1 板块级(样本≥MIN_SAMPLES)+L2 总兜底 ④get_strategy_weight 回退链(板块→全部→跨环境→样本最多→1.0) ⑤apply_evolution_weight 支持 per-item board_key | ✅ run_evolution_round 0.8s 完成 130 组；L2 34 行正确；L1=0 属样本碎（112 板块组无一≥10，回退链生效，随数据积累自动激活） |
| Phase 2 | screener 按个股板块读权重；tail 填 board + board_key 逐只加权 | ✅ 语法+逻辑 |
| Phase 3 | refine_skills 板块化：skill_key='all'(L2) + 'board:xx'(L1, 样本≥10) | ✅ 16 个 L2 技能 |
| Phase 4 | strategy_parameter 加 board（模型+迁移2行+get_strategy_params/_save_param 回退链） | ✅；按板块回放搜索留待样本积累 |
| 双核统一 | 核实 refine_skills 与 run_evolution_round 均用 eval_window 周期匹配+同阈值，口径已一致 | ✅ 无需改码 |
| D6③ | market_environment 接入早盘宝竞价子环境（读 DATA_DIR/morning/morning_<today>.json 的 auction_trend/signal，返回 auction 字段） | ✅ API 验证 env=牛 auction=flat(涨853/跌1241) |

## 过程中新发现并修复
- **概念板块同日二次刷新 bug**（21:00 实战暴露）：update_concept_boards 把 _exists(布尔) 当 ORM 行用 → 当天已有板块行时 AttributeError → 概念刷新失败。已修（直接查 ORM 行），重跑 504 板块更新 503+新增1 成功。
- **21:00 daily_check 首跑验证**：重排生效（概念刷新 21:00:00 首步）+ 进化兜底守卫命中（"进化兜底跳过：今日进化已完成"，0.1s 完成，8-27 是 2.5h+ 卡死）——**今早两个修复全部实战验证**。整链 11 分钟跑完。

## 遗留（已登记 schedule.md，8-29 续）
- D1 续：Phase 4 按板块回放参数进化；Phase 5 全量 pytest 回归
- D3：run_industry_screener 补板块权重读取
- D6 ①尾盘宝 tail_dim 独立进化；②终极策略建仓 1/3/5 日真实胜率跟踪表
- D7：watchdog 调度器活性检查（方案B，防 8-28 静默停摆重演）

## 执行记录要点
- 迁移脚本：scripts/migrate_skill_weight_board_20260828.py、migrate_param_board_20260828.py（备份在 data/backups/）
- 20:05 进化 round 3 正常完成（182 记录）；20:30 indicator_refresh 与迁移锁竞争已用 timeout=120 解决
- 多次 UAC 提权重启部署（用户协助点击）
