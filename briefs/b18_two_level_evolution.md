# B18 两级进化架构 细化实施方案（规划稿，2026-08-28 启动）

> 类型：实施规划（待 8-28 执行）。日期：2026-08-26。
> 依据：B17 架构设计 + `knowledge/decisions/2026-08-26-two-level-arch.md` + 现状审计（subagent，只读）。
> 目标：L1 板块内按功能策略因子单独进化 → L2 总进化（全策略因子终极进化），最终为年盈利 80%/60%/≥50% 服务，坚持"少亏>选股"、"宁缺毋滥"。

---

## 0. 架构目标（用户申明）

各板块根据不同功能依赖的策略因子不同，进行**板块内单独进化（L1）**；总进化（L2）在策略在所有板块进化的集合之上做**终极进化**，总进化策略 = 全策略因子进化。

```
L1 板块内   ：候选(板块×策略×因子) 按板块分组统计胜率 → 板块级权重/参数
L2 总进化   ：跨板块汇总所有策略因子 → 终极权重/参数（兜底 + 全局研判）
```

---

## 1. 现状对照（改造基线）

### 1.1 已具备的基础
| 项 | 现状 | 结论 |
|---|---|---|
| master_strategy | 已存"环境×板块×策略"（唯一约束 environment+board+strategy_type） | 知识层已有板块粒度 |
| morning 竞价维度 | `morning_dim:` 完整闭环（记录→分组→master→下发→选股加权） | **唯一模板** |
| industry 板块 | 只到 master_strategy，未下发；run_industry_screener 不读权重 | 半闭环 |
| factors JSON | strategy_evolution.factors 可自由扩展（现用 industry/morning_dims） | 板块/因子快照底座 |
| evolution_skill.skill_key | String(60)，可承载 `board:半导`；现恒为 "all" | 能力闲置，可承载板块 |

### 1.2 须打通/改造的点
| 项 | 现状 | 改造 |
|---|---|---|
| 行业口径 | run_screener 用 StockBasic.industry；进化分组用 StockBoard.board | **统一用 StockBoard**（前置） |
| 权重下发 | 第4步把 (env,board,stype) 合并回 (env,stype)，板块级权重丢失 | 去合并，下发 (env,board,stype) |
| 选股加权 | screener/tail/watch/report 只按 (env,stype) 读权重、无板块 | 传板块参数 |
| 参数进化 | 全局一套，无板块/环境；strategy_parameter 硬编码 environment="全部" | 加板块维度 |
| get_strategy_weight | 回退链：env+stype → 全部+stype → 任意样本最多 → 1.0 | 加 board 维度回退 |
| strategy_skill_weight | 无 board 列，唯一约束 (env,stype) | **加 board 列**，唯一约束 (env,board,stype) |

---

## 2. 表结构变更（2 张表，需迁移）

### 2.1 strategy_skill_weight —— 加 board 列（核心）
```sql
-- 现状
CREATE TABLE strategy_skill_weight (
  id INTEGER PRIMARY KEY,
  environment VARCHAR(10) NOT NULL DEFAULT '全部',
  strategy_type VARCHAR(40) NOT NULL,
  weight FLOAT DEFAULT 1.0,
  status VARCHAR(10) DEFAULT '观察',
  sample_count INTEGER DEFAULT 0,
  win_rate_3d FLOAT,
  updated_round INTEGER DEFAULT 0,
  last_updated VARCHAR(19) DEFAULT '',
  UNIQUE(environment, strategy_type)            -- 旧唯一约束
);
-- 目标
ALTER TABLE strategy_skill_weight ADD COLUMN board VARCHAR(30) NOT NULL DEFAULT '全部';
-- 需重建唯一约束 (environment, board, strategy_type)：
-- SQLite 不能直接 ALTER UNIQUE，需重建表（见 2.3 迁移方式）
```
说明：board 存行业板块名 / "全部"；morning 维度仍用 strategy_type=`morning_dim:<能力名>`，board="全部"。

### 2.2 strategy_parameter —— 加 board 列
```sql
ALTER TABLE strategy_parameter ADD COLUMN board VARCHAR(30) NOT NULL DEFAULT '全部';
-- 唯一约束 (environment, strategy_type) → (environment, board, strategy_type)，需重建
```

### 2.3 SQLite 迁移方式（SQLAlchemy + 服务启动扩展）
项目服务启动 `create_all` 只建新表、不改旧表。改动需：
1. **迁移脚本**（一次性，8-28 启动前跑）：用 `PRAGMA table_info` 检查列是否存在，不存在则重建表（复制数据+新表+删旧表+rename）。参照项目已有迁移惯例。
2. **模型同步**：`models/master_strategy.py` StrategySkillWeight 加 `board`；`models/strategy_parameter.py` 加 `board`；唯一约束改三元组。
3. **兼容**：master_strategy 已有 board 列（无需改）；evolution_skill.skill_key 已可承载板块（无需改表）。

---

## 3. 回退链设计（板块样本不足的关键）

板块×策略分组后样本会被切碎（MIN_SAMPLES=10、淘汰 n≥20），必须设计回退，否则大量分组落入"观察/样本不足"。

### 3.1 权重回退链（get_strategy_weight 改造）
```
1. 精确 (env, board, stype)         # 板块级权重（首选）
2. (env, "全部", stype)             # 当前环境的总策略权重
3. ("全部", board, stype)           # 跨环境的同板块权重
4. ("全部", "全部", stype)           # 全局总权重
5. 默认 1.0
```
优先级体现：**板块强>当前环境总>同板块跨环境>全局>默认**。morning 能力维度(`morning_dim:`)沿用现有逻辑（board 全为"全部"）。

### 3.2 参数回退链（get_strategy_params 改造）
```
(env, board, stype) → (env, "全部", stype) → ("全部","全部",stype) → 默认参数
```

---

## 4. 各模块改造清单（函数级）

### A. 中枢层 master_strategy_service.py
| 位置 | 改动 |
|---|---|
| `run_evolution_round` 第2步分组（L116-146） | 三套分组（morning 维度/industry factors.industry/其他 _board_of）统一：先解析个股板块（StockBoard），morning 特例拆能力维度。industry 也用 StockBoard 口径（不再用 factors.industry 自报） |
| 第4步下发（L221-277） | `env_strategy` 键由 `(env, stype)` → `(env, board, stype)`，不再合并板块。唯一约束改三元组后 upsert 按 (env,board,stype) |
| `get_strategy_weight`（L431-472） | 加 `board` 参数，回退链按 §3.1 实现 |
| `apply_evolution_weight`（L475-506） | 加 `board` 参数；个股板块经 `_board_of` 查；morning 走能力维度逻辑 |
| `_board_of`（L80-97） | 保持用 StockBoard；若 stock 未分类返回"未分类"，**改为返回"全部"**（消除"未分类"与"全部"分裂） |

### B. 数据链 evolution_service.py
| 位置 | 改动 |
|---|---|
| `record_daily_strategies`（L67-292） | 为 screener_*/tail/microdragon/watch_*/build_candidate 补 `factors`：板块名（StockBoard）+ 因子/条件快照。morning、industry 已带 factors，复用 |
| `_morning_dims`（L309-342） | 泛化为通用 `_record_dims` 或保留，供板块/因子快照复用 |
| `refine_skills`（L450-535） | `skill_key="all"` → 按板块写 `skill_key`（如 `board:半导体`）；evolution_skill 唯一约束已支持 |

### C. 选股侧
| 位置 | 改动 |
|---|---|
| `screener_service.py` run_screener（L546-566） | 读权重时传板块；`industry` 字段统一用 StockBoard |
| `screener_service.py` run_industry_screener（L146-220） | **补上权重读取**（现在完全不读），按板块/总策略 |
| `tail_service.py`（L469-472）、`tomorrow_watch_service.py`（L101-145）、`report_service.py`（L120） | `apply_evolution_weight`/`get_strategy_weight` 传板块 |
| `screener_service.py` L531（stock.industry） | 统一改 StockBoard（消除双源） |

### D. 参数进化 strategy_evolve_params.py
| 位置 | 改动 |
|---|---|
| `PARAM_GRID`（L32-45） | 扩充策略网格（补 value_pick/quality_growth/trend_follow/bottom_reversal 等） |
| `evolve_parameters`（L144-287） | 回放按板块过滤（day_data 带板块标记），按 (board,stype) 统计最优参数 |
| `_save_param`（L290-309） | environment 不再硬编码"全部"，写 (env,board,stype) |
| `get_strategy_params`（L71-90） | 回退链按 §3.2 |

### E. 口径统一前置（Phase 0，最重要）
- 全局行业用 **StockBoard**（board_service 已建）。run_screener 的 stock.industry 一律改为 StockBoard 查询。
- 校验：StockBoard 覆盖率是否接近 100%（board_service backfill_board_em 用于补齐东财行业）。

---

## 5. 测试方案（回归 + 新增）

### 5.1 回归（现有测试，改造后必须通过）
- `tests/test_master_strategy.py`：已断言 industry 按"半导体"板块聚合进 master_strategy（L100-103）——**这是本次改造的核心验证**。改造后需更新断言（若 board 改 StockBoard 口径）。
- 全量 `pytest -q`（341+，5-25 分钟）。

### 5.2 新增单元测试
- `test_two_level_evol.py`：
  - 各策略记录带板块/因子 factors（record_daily_strategies）
  - 第4步下发生成 (env,board,stype) 粒度权重 → strategy_skill_weight 有 board 记录
  - `get_strategy_weight(env, board, stype)` 回退链正确（板块→总→同板块→全局→默认）
  - morning 能力维度 + 板块能共存
- `test_get_strategy_weight_board.py`：回退链各分支。
- **注意**：测试用 `_cleanup` 会清 strategy_skill_weight/master_strategy/evolution_round（见 B17 教训），**别在运行中的生产库跑**——用独立测试库或跑后重建。

### 5.3 人工验证（改造后）
- `/api/v1/evolution/dashboard` 看到板块级 master_strategy + strategy_skill_weight(board 字段)。
- 早盘宝/选股器 `apply_evolution_weight` 按板块加权生效。

---

## 6. 分阶段任务（8-28 启动，按序执行）

### Phase 0：统一行业口径 + 补充概念板块映射（前置，独立可验证）
1. run_screener 行业用 StockBoard；校验 StockBoard 覆盖率。
2. **【概念板块映射】（2026-08-26 调研新增，两级架构关键数据基础）**：
   - StockBoard 只覆盖 147 个行业，**无任何题材概念板块**（AI/算力/半导体/芯片/机器人 均 0 个）。两级架构"板块内单独进化"需要**个股→多概念板块**映射与各板块当日涨幅。
   - 方案：落**东财 `slist` 个股→所属全部行业/概念/地域板块**（借鉴 simonlin1212/a-stock-data；一个请求/股），入库新表 `stock_concept`(symbol→概念板块集合+当日涨幅+龙头股)。
   - 概念板块行情+成分股可直接用 akshare（stock_board_concept_name_em/cons_em，东财同源）；不必引入 levistock(与akshare重叠)。详见 knowledge/decisions/2026-08-26-datasource-research.md。
- 交付：选股+进化同口径 + 概念板块映射基建。

### Phase 1：中枢层 L1 打通（核心）
2. master_strategy 分组统一；第4步去合并；strategy_skill_weight 加 board 列（模型+迁移）；改唯一约束。
3. `get_strategy_weight`/`apply_evolution_weight` 加 board 参数 + 回退链。
- 交付：板块级权重下发。

### Phase 2：选股侧接入板块权重
4. screener/tail/watch/report 传板块；run_industry_screener 补权重。
- 交付：所有选股功能读板块权重。

### Phase 3：进化技能板块化
5. refine_skills 按板块写 skill_key；record_daily_strategies 补因素 factors。
- 交付：evolution_skill 板块粒度。

### Phase 4：参数进化分级（L2）
6. PARAM_GRID 扩策略；evolve_parameters 按板块过滤；strategy_parameter 加 board；回退链。
- 交付：板块级参数进化。

### Phase 5：L2 总进化 + 全量回归
7. 跨板块汇总总进化（total 权重兜底）；跑全量 pytest；人工验证 dashboard。
- 交付：两级架构闭环。

---

## 7. 风险与回滚

| 风险 | 对策 |
|---|---|
| 样本切碎 → 大量"观察" | 回退链（§3.1/3.2）+ 数据积累期后样本更足 |
| 改造污染进化数据 | 8-28 启动避开进化任务窗口；先迁移脚本、统一口径，再动中枢 |
| 行业口径不一致 → 分组分裂 | Phase 0 先统一，用 StockBoard |
| SQLite 改唯一约束 | 重建表脚本，先备份 stock_tool.db（backups/ 有每日备份） |
| 回归破坏 | 全量 pytest + 保留 test_master_strategy 板块断言 |
| 记忆/决策丢失 | 同步到 knowledge/decisions（本规划 + B17） |

**回滚**：恢复 `backups/stock_tool_YYYYMMDD_*.db` + 还原代码（本次改动集中在 B 列出的函数，可 git/文件快照）。

---

## 8. 执行约定（发令者）
- **8-28 20:30 统一启动**（用户指定）。由本 agent（发令者）直接实现，按 Phase 0→5 顺序，每 Phase 独立验证。
- **双核口径问题一并处理（8-28）**：`refine_skills`（evolution_skill）与 `run_evolution_round`（strategy_skill_weight）对同一策略评估标准不同，需统一字段口径（详见 `knowledge/troubleshooting/2026-08-26-screener-industry-empty.md` 遗留节）。
- 实现细节、需要的开源库（如板块行情/因子计算）自行下载，不逐个征求用户。
- 每完成一个 Phase 同步记录到 `knowledge/evolutions/` + `briefs/`。
- 8-26 已先期修复：run_screener 行业空值（StockBasic.industry → StockBoard 口径），构建板块级进化的地基。
