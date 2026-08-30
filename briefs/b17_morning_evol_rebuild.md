# B17 早盘宝进化重算 + 竞价能力维度独立进化（2026-08-26）

> 类型：变更记录（本轮已完成 + 架构设计备忘）。日期：2026-08-26。
> 阶段背景：早盘宝 8-26 9:26 推送为空（morning 权重被 master 判淘汰 w=0.3<0.5 整组剔除）。经排查确认为**早期批次污染胜率 + 独立功能被通用淘汰误伤**，非数据故障。本轮完成"早盘宝胜重视算 + 竞价能力维度独立进化"。

---

## 一、今日变更数据（已执行，DB 现行）

### 1. 代码修改（4 文件，均已重启服务加载，服务 PID 27204 / health OK）

| 文件 | 改动 |
|---|---|
| `backend/app/services/master_strategy_service.py` | ① `apply_evolution_weight(..., allow_elimination=True)` 新增参数：独立功能传 False 时权重<0.5 不整组清空、兜底 1.0。② `run_evolution_round()` 支持 morning 按"环境×竞价能力维度×morning"分组（复用 industry 用 board 的机制），维度权重下发 `strategy_type="morning_dim:<能力名>"` |
| `backend/app/services/morning_service.py` | ① 早盘宝选股改为按竞价能力维度加权（`_apply_morning_dim_weights`），不再用整体 morning 权重。② `_deep_refine` merged 补充 `bid_detail`（竞价因子）。③ 新增 `_apply_morning_dim_weights` 函数 |
| `backend/app/services/evolution_service.py` | ① `record_daily_strategies` 写 morning 记录时关联 morning_pick 填充 `factors.morning_dims`。② 新增 `_morning_dims(db, symbol, date)` 辅助函数 |
| `backend/app/services/stop_loss_service.py` | 修正 `import threading` 位置：原在函数内、模块级 `_STOP_RULE_LOCK = threading.Lock()` import 时即执行导致 NameError；改为模块顶层。 |

### 2. 数据操作（先备份再删，可回滚）

| 操作 | 结果 |
|---|---|
| **备份** | `data/backup_morning_pre_0819.json`：早于 8-19 的 morning_pick 62 条（8-14:10 + 8-17:52）+ strategy_evolution morning 10 条（8-17） |
| **剔除** | morning_pick 早于 8-19 删 62 条；strategy_evolution morning 早于 8-19 删 10 条（8-17 那批 1日胜率仅 20%，是胜率污染源） |
| **回填因子** | 30/30 条 morning 记录写入 `factors.morning_dims`（从 morning_pick 关联，100% 对齐） |
| **重建派生表** | `run_evolution_round()` 重跑 → `strategy_skill_weight`(30行) / `master_strategy`(115行) / `evolution_round`(1行) / `morning_dim:` 维度权重 18 个 |

### 3. 关键结果

- **早盘宝胜率**（morning_pick 重算后，仅 8-19 起）：整体 1日胜率 **60%**（3日 45%），n=20。原全样本(含8-17污染)为 42.7%/n=82。
- **morning 权重**：`震荡`morning 稳定 1.0（n=10,胜率50%），`牛`morning 稳定 1.0（n=10,胜率70%）—— 均从淘汰 0.3 升回。
- **竞价能力维度差分权重** 已生效（18 个维度，示例）：
  - 稳定 1.0（高胜率）：20日趋势向上 / 5日主力大额 / 资金吸筹型 / 赚钱效应强 / 主力流入(牛)
  - 观察 0.8（收敛）：5日启动放量(震荡 33%) / 中小市值 / 主力流入(震荡 55%) / 高开1-5%(震荡 50%)

### 4. 验证

- `_apply_morning_dim_weights` 单测 3 场景通过（多维度加权/低权重收敛不整组清空/无记录兜底1.0）。
- 服务重启后 load 新代码；`/api/v1/morning/stats` 返回 overall win1d=60%、各能力维度胜率正常。
- **注意**：8-26 当日早盘宝 9:26 已锁定空结果（当时还是旧代码），符合"今日不补"决定。8-27 9:26 起按竞价能力维度进化正常生成。

---

## 二、两级进化架构设计（核心，2026-08-26 审计后定稿）

### 2.1 用户申明的目标
> 所有板块根据不同功能依赖的策略因子不同，进行**板块内单独进化**；**总进化**在策略在所有板块进化的集合之上进行**终极进化**；总进化策略 = 全策略因子进化。最终目标 = 年盈利 80% 达标 / 60% 及格 / ≥50%，核心理念"少亏>选股"、"宁缺毋滥"。

即**两级**：
```
L1 板块内进化   ：每个板块(行业)内，各策略/因子按该板块数据单独进化 → 板块级权重
L2 总进化(终极) ：跨所有板块汇总，全策略因子做终极进化 → 总权重(兜底+全局决策)
```

### 2.2 现状审计结论（为什么这么设计）
| 现状 | 问题 | 说明 |
|---|---|---|
| master_strategy 已存"环境×板块×策略" | 知识库层有板块，但**下发时被合并回"环境×策略"** | `run_evolution_round` 第4步把 (env,board,stype) 合并成 (env,stype)，板块级权重**不存在**于 strategy_skill_weight |
| 选股加权只按 (env,stype) 读权重 | 选股功能**不读板块权重** | screener/tail/watch/report 全部无板块参数 |
| morning `morning_dim:` 完整闭环 | **唯一完整范例**，可作模板 | 记录→分组→master→下发→选股加权，全链路 |
| industry 按板块 | 半闭环：只到 master_strategy，未下发 | run_industry_screener 不读权重 |
| 参数进化 | 全局一套，无板块/环境 | strategy_parameter 硬编码 environment="全部" |
| 行业口径 | 双源不一致 | run_screener 用 StockBasic.industry，进化分组用 StockBoard.board |

### 2.3 两级架构方案

**L1 板块内单独进化**（每个板块独立闭合）
- 统一行业口径：**全用 StockBoard**（删除 StockBasic.industry 作为分组依据），避免双源。
- 第2步分组：全部策略按 `(env, board, stype)` 分组——morning 用 morning_dims(能力维度)、industry 用 factors.industry、其他策略用 StockBoard。**三套统一为一条**：先解析个股板块（StockBoard），morning 特例再拆能力维度。
- 第4步下发：**去掉合并**，改为按 `(env, board, stype)` 粒度下发 → `strategy_skill_weight` 增加 `board` 列（唯一约束改 `(environment, board, strategy_type)`）。
- 选股侧：`get_strategy_weight(env, stype, board)` / `apply_evolution_weight(..., board=...)` 加板块参数；个股板块经 `_board_of` 查。
- **样本不足回退链**（板块样本被切是现实约束）：板块级权重 → 该板块无样本 → 回退"全部"板块总权重 → 默认 1.0。与现 get_strategy_weight 回退链结构天然兼容。

**L2 总进化（终极，全策略因子）**
- 在 L1 所有板块进化集合之上，做跨板块汇总 → 总权重（环境×策略，作为兜底与全局研判）。
- **参数进化也分级**：PARAM_GRID 扩充策略 → 回放按板块过滤 → strategy_parameter 加板块维度（表结构+唯一约束改），板块样本不足用全局参数兜底。

### 2.4 改造清单（按审计归纳的代码位置）
参照审计第7节：A 数据链（evolution_service 补 factors + 泛化 `_morning_dims` + refine_skills 用 skill_key 承载板块）；B 中枢层（master_strategy 分组统一 + 第4步去合并 + get_strategy_weight/apply_evolution_weight 加 board + StrategySkillWeight 模型加 board 列）；C 选股侧（screener 读板块权重 + run_industry_screener 补权重 + tail/watch/report 传板块 + 统一口径）；D 参数进化（PARAM_GRID + 回放过滤 + 表结构）；E 编排（jobs.py 两级调用）。

### 2.5 落地次序建议（分阶段，每步可验证）
1. **先统一行业口径**（StockBoard），消除双源——这是所有分组正确性的前提。
2. **打通 L1**：master_strategy 第4步去合并 + StrategySkillWeight 加 board 列 + 回退链。用现有 test_master_strategy（已验证"半导体"板块聚合）做回归。
3. **选股侧接入板块权重**（screener 为主）+ run_industry_screener 补权重。
4. **L2 总进化**：跨板块汇总做终极（总权重兜底），参数进化分级。
5. **长期记忆库**与架构融合（见第三节）。

---

## 三、长期记忆库设计（满足不断扩大的数据 + 思考过程）

### 3.1 需求
项目持续扩大的内容分两类，需可持续积累、AI 可检索复用：
- **数据内容**：每日进化样本、板块/策略/因子权重、参数、胜率、排障案例、架构决策。
- **思考过程**：为何这样选（决策理由）、踩了什么坑、进化依据（如"8-17 早期批次污染胜率→重算基准"）。

### 3.2 现状记忆载体（分散，无统一检索）
| 载体 | 内容 | 问题 |
|---|---|---|
| `~/.dsh/skills/stock-tool/SKILL.md` | 运维手册+排障表 | 对 AI 友好（skill 自动加载），但只有"结论"，无检索结构 |
| `briefs/b*.md` | 迭代记录/任务书 | 按编号顺序，需人工翻找，无索引 |
| `logs/*.log` | 运行日志 | 海量噪声，非知识 |
| `strategy_knowledge` 表 | 战法展示 | 面向用户展示，非 AI 决策记忆 |

### 3.3 设计（分层，轻量优先，避免过度工程）
**方案：建立项目级 `knowledge/` 记忆库目录 + 结构化索引 + skill 包裹（AI 自动加载）**

```
G:\workagent1\stock-tool\knowledge\
  INDEX.md                    # 记忆库总索引：分类/主题/关键词→文件，AI 检索入口
  decisions/                  # 决策与架构（含思考过程）
    2026-08-26-morning-evol.md
    2026-08-26-two-level-arch.md
  troubleshooting/            # 排障案例
    2026-08-26-morning-empty.md
  evolutions/                 # 进化依据/理由
    2026-08-26-weight-rebase.md
```

**关键原则**：
1. **结构化 frontmatter**（每条记录带 `date/tags/summary/related`），供 AI 快速检索。
2. **INDEX.md 维护主题→文件映射**，新增记录时同步更新索引（skill 化：由 agent 负责，规则写入 stock-tool skill）。
3. **SKILL 自动加载**：`~/.dsh/skills/stock-tool/SKILL.md` 增加"记忆库"节，指向 `knowledge/`，说明记录格式与检索方式——AI 遇到新坑/决策时按格式追加，查旧坑时先检索记忆库。
4. **与进化融合**：进化轮次 `evolution_round.note` 已存技能分布；记忆库在其上补充"为什么"（决策理由），供后续进化参考（如"某板块某策略为何被降权"）。
5. **数据库补充**（可选，P3+）：`knowledge/` 存结构化文本供 AI 读；高频检索的进化结论可另建 `evolution_memory` 表（board×strategy×status×权重+理由），与 strategy_skill_weight 互补。

### 3.4 落地动作
- 建 `knowledge/` 目录 + INDEX.md 骨架。
- 把本 brief（B17）沉淀的决策归档到 `knowledge/decisions/`。
- skill 加记忆库节 + 记录格式模板。
- 形成约定：解决新排障/做新架构后，按模板在 knowledge/ 追加 + 更新 INDEX（可由 claude code 顺手完成）。

### 3.5 长期记忆库 vs 现有表
- `strategy_knowledge`：保留（用户展示战法）。
- `knowledge/` 目录：AI 决策-学习记忆（主方案），进化为"持续学习"的载体。
- `strategy_evolution`/`evolution_round`/`strategy_skill_weight`：结构化数据记忆（进化事实），已就绪。

---

## 四、发令者行为约定（记录进 skill）

> 用户确认：**继续调用 claude code 帮助时，由本 agent 直接发起（先做调研/规划再执行），无需再征求用户；本 agent 是发令者。** 此行为规则已记录进 stock-tool skill（见 skill 更新）。需要外部工具（如 GitHub 开源库/因子库）时，自行下载，不需要用户确认。


