# B19 两级架构 + 三功能深度 启动清单（2026-08-28 20:30 执行）

> 类型：执行清单（20:30 启动时直接照做）。日期：2026-08-28。
> 依据：b18 两级架构实施方案 + knowledge/decisions/2026-08-27-three-feature-positioning.md。
> 补充：b18 的 Phase 0-5 + 双核口径统一 + 三功能深度部分（D6）。

---

## 0. 启动前提（预检已确认）

| 项 | 状态 | 说明 |
|---|---|---|
| master_strategy | ✅ 已含 board 列 | 两级架构中枢层基础 |
| **strategy_skill_weight** | ⚠️ **缺 board 列** | Phase 1 需加（SQLite 迁移：PGN 重建表 + 唯一约束改三元组）|
| StockBoard 板块口径 | ✅ 覆盖5917只(无缺口) | Phase 0 统一口径基础 |
| 概念板块映射 | ⚠️ 覆盖347/504 | 辅助数据，不阻塞核心；concept_backfill 继续补 |
| 样本 | ⚠️ 部分策略仅9 | 板块进化后样本碎→回退链处理（预期）|
| 8-28 K线 | 盘后才有 | 20:30 启动时8-28数据应已就绪 |

---

## 1. 执行顺序（按依赖，每步验证）

### Phase 0：统一口径 + 概念板块基建
- [ ] ① run_screener 行业统一用 StockBoard（`screener_service.py` 已改 board_map，确认生效）
- [ ] ② 概念板块映射持续补全（concept_backfill 自动跑，20:30 时 8-27/8-28 覆盖继续）
- **验证**：选股+进化同口径；概念板块覆盖持续推进

### Phase 1：中枢层 L1（核心，必做）
- [ ] ③ `master_strategy_service.run_evolution_round` 分组统一（morning 维度/industry/其他→StockBoard 统一）
- [ ] ④ 第4步去合并：`(env, board, stype)` 下发（不再合并 `(env, stype)`）
- [ ] ⑤ `strategy_skill_weight` 加 board 列（模型+迁移脚本）+ 唯一约束改 `(environment, board, strategy_type)`
- [ ] ⑥ `get_strategy_weight`/`apply_evolution_weight` 加 board 参数 + 回退链（板块→总→默认1.0）
- **验证**：板块级权重能下发；`test_master_strategy` 回归

### Phase 2：选股侧读板块权重
- [ ] ⑦ screener/tail/watch/report 传 board；`run_industry_screener` 补权重（现在完全不读）
- **验证**：所有选股功能按板块读权重

### Phase 3：进化技能板块化
- [ ] ⑧ `refine_skills` skill_key 按板块写（board:半导体）；`record_daily_strategies` 补 factors
- **验证**：evolution_skill 板块粒度

### Phase 4：参数进化分级（L2）
- [ ] ⑨ PARAM_GRID 扩策略；`evolve_parameters` 按板块过滤；`strategy_parameter` 加 board + 回退链
- **验证**：板块级参数进化

### Phase 5：L2 总进化 + 回归
- [ ] ⑩ 跨板块汇总总进化（total 兜底）；全量 pytest；人工验证 dashboard
- **验证**：两级架构闭环

### 双核口径统一（8-28 一并做）
- [ ] ⑪ `refine_skills`(pct_3d) vs `run_evolution_round`(pct_1d) 字段口径统一（见 troubleshooting/2026-08-26-screener-industry-empty.md 遗留节）

### 三功能深度（D6，8-28 随两级架构）
- [ ] ⑫ 尾盘宝板块/维度独立进化（tail_dim + 板块权重接入）
- [ ] ⑬ 终极策略建仓真实胜率验证闭环（建仓后回填1/3/5日→统计胜率）
- [ ] ⑭ 早盘宝 auction_trend 接入总策略环境（market_environment 竞价子环境）

---

## 2. 风险与回滚
| 风险 | 对策 |
|---|---|
| 样本切碎→大量观察 | 回退链（板块→总→默认1.0）；数据积累后逐步差异化 |
| 改造污染进化数据 | 20:30 进化任务跑完后启动；先迁移/统一口径再动中枢 |
| SQLite 改唯一约束 | 重建表脚本，先备份 stock_tool.db（backups/ 每日备份）|
| 回归破坏 | `test_master_strategy`（半导体板块断言）+ 全量 pytest |

## 3. 执行约定
- 20:30 由本 agent（发令者）按 Phase 0→5 + 双核 + D6 顺序执行，每 Phase 独立验证。
- 每完成一个 Phase 记录到 knowledge/evolutions + schedule.md（状态更新）。
- 需外部工具/开源库自行下载，不逐个征求用户。
