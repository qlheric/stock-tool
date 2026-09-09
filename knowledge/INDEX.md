# stock-tool 记忆库索引（INDEX）

> 本目录是 stock-tool 的**长期记忆库**：持续积累"数据内容 + 思考过程"，供 AI（本 agent / claude code）在后续决策、排障、进化时检索复用。
> 新增内容时：按类别在对应子目录追加记录（带 frontmatter），并同步更新本索引。规则详见 `~/.dsh/skills/stock-tool/SKILL.md` 的"记忆库"节。

## 类别

| 类别 | 子目录 | 内容 |
|---|---|---|
| 决策 / 架构 | `decisions/` | 重大架构决策、两级进化设计、记忆库设计（含思考过程） |
| 排障 / 踩坑 | `troubleshooting/` | 问题现象→根因→修复（AI 排障时优先检索） |
| 进化依据 | `evolutions/` | 为何这样进化（权重重算/降权理由），与 strategy_evolution 事实互补 |

## 主题 → 文件 映射

### 决策 / 架构

| 主题 | 文件 |
|---|---|
| 早盘宝进化重算 + 竞价能力维度独立进化 | `decisions/2026-08-26-morning-evol-rebuild.md`（+ briefs/b17_morning_evol_rebuild.md 完整记录） |
| 两级进化架构（板块内单独进化 → 总进化） | `decisions/2026-08-26-two-level-arch.md`（+ **briefs/b18_two_level_evolution.md 细化实施方案**） |
| 长期记忆库设计 | `decisions/2026-08-26-memory-design.md` |
| **进化增强而非放弃（核心理念）** | `decisions/2026-08-26-evolution-philosophy.md` |
| **数据源工具调研 + 概念板块映射缺口** | `decisions/2026-08-26-datasource-research.md` |
| **三功能定位优化（早盘宝服务总策略/尾盘宝独立胜率/终极策略复盘展示）** | `decisions/2026-08-27-three-feature-positioning.md` |
| **长期记忆方案评估：Mem0 不引入** | `decisions/2026-08-28-mem0-evaluation.md` |
| **GitHub 插件调研（本体/指标/进化三线推荐清单）** | `decisions/2026-08-28-plugin-research.md` |
| **DSH 插件安装（记忆/搜索/稳定/省token/长期会话 8 个激活）** | `decisions/2026-08-29-dsh-plugins-install.md` |
| **服务端口变更 8000→8765** | `decisions/2026-08-28-port-change.md` |
| **数据源容错审计与补齐（双源矩阵）** | `decisions/2026-08-28-datasource-fallback-audit.md` |
| **独立战法：微龙/A杀反抽 不参与终极进化** | `decisions/2026-08-28-independent-tactics.md` |
| **终极进化五项深化（L2达标汇总/Optuna/empyrical/pandas-ta/建仓验证）** | `decisions/2026-08-28-ultimate-evolution-deepening.md` |
| **发令者工作手册（本机工作流清单：DSH工具/claude code/技能/学习闭环）** | `decisions/2026-08-29-commander-playbook.md` |
| **投资理财炒股理论专题（行为金融/仓位管理/动量反转/情绪周期游资/止损盈亏比 → 函数级落地建议+Top5）** | `decisions/2026-08-29-investment-theory-study.md` |
| **Tushare 接入实测（免费档1次/小时限频/积分档位/每日交叉校验方案）** | `decisions/2026-08-30-tushare-integration.md` |
| **Obsidian 协同工作纪律（老大指令：记录即真相/落库闭环/一致性铁律/三案教训 → skill v2）** | `decisions/2026-09-01-obsidian-collab-discipline.md` |
| **进化理想分阶段计划（讨论中：Q1 目标=系统级三线，问答逐轮记录）** | `decisions/2026-09-01-evolution-ideal-plan.md` |
| **全员技能盘点与采用决策（E2E基建/平行审查/技能巡检规则；修复 Claude 技能过时信息）** | `decisions/2026-09-01-team-skills-audit.md` |
| **豆包投研技能包学习闭环（13 包精读→12 概念+落地手册→P0/P1/P2 映射进化理想）** | `decisions/2026-09-01-doubao-skills-learning.md` |
| **OMTM 阶段关键指标口径（每阶段唯一关键指标：样本量→三线进度→模拟胜率→实盘收益）** | `decisions/2026-09-03-omtm-kpi.md` |
| **财务因子 IC 结果驱动的 E2 因子策略决策（5A：短线不配权/量价补位/显著性门槛制度化/毛利率反向观察）** | `decisions/2026-09-09-financial-factor-ic-gate.md` |

### 排障 / 踩坑

| 主题 | 文件 |
|---|---|
| 早盘宝推送为空（morning 权重被误淘汰） | `troubleshooting/2026-08-26-morning-empty.md` |
| run_screener 行业空值（StockBasic.industry 未填充 → 统一 StockBoard） | `troubleshooting/2026-08-26-screener-industry-empty.md` |
| 板块补齐失败（StockBasic.market 为空 → 东财 F10 后缀误判 SZ → `_infer_market` 按前缀推断） | `troubleshooting/2026-08-27-board-market-empty.md` |
| 尾盘宝"疑似失效"误判（近10笔集中单日） | `troubleshooting/2026-08-26-tail-fail-alert.md` |
| 乐咕活跃度 No tables found（外源盘中时序，非bug） | `troubleshooting/2026-08-26-legu-activity.md` |
| 东财概念接口被IP封 → 改用 push2delay | `troubleshooting/2026-08-26-em-push2delay.md` |
| 断网污染进化 + 自动保护 | `troubleshooting/2026-08-27-disconnect-evol-protect.md` |
| 复盘各段数据源 (不依赖K线, 澄清) | `troubleshooting/2026-08-27-review-datasource.md` |
| 微信Bot定时任务失败 (SYSTEM身份 Path.home 错) | `troubleshooting/2026-08-27-weixin-system-path.md` |
| 前端复盘缓存 vs 手机推送割裂 | `troubleshooting/2026-08-27-review-cache-push.md` |
| 插件安装（venv无pip/导入名差异/pytz缺失） | `troubleshooting/2026-08-28-plugin-install.md` |
| 主页"数据源失败"（乐咕盘中No tables + market无兜底 → 降级修复） | `troubleshooting/2026-08-28-overview-datasource-fail.md` |
| 运行监控发现4问题（概念板块陈旧/进化兜底卡死/重复板块码/腾讯短暂故障） | `troubleshooting/2026-08-28-monitoring-findings.md` |
| 调度器静默停摆（16:50 补拉后定时任务全停，watchdog 盲区） | `troubleshooting/2026-08-28-scheduler-stall.md` |
| 8-28 复盘生成失败（重启杀任务+内存失控 → 独立进程重生成） | `troubleshooting/2026-08-28-report-generation-fail.md` |
| 非交易日（周末）任务守卫修复（concept/进化兜底误报） | `troubleshooting/2026-08-29-weekend-guards.md` |
| b19 重构丢失 morning_dim 维度下发（权重冻结）→ 恢复+tail_dim 同路径 | `troubleshooting/2026-08-29-morning-dim-dispatch-lost.md` |
| 赚钱效应闸门永远"当日数据未产生"（K线盘后落库时序错配）→ 分层判定修复 | `troubleshooting/2026-08-31-money-gate-pending.md` |
| **uv sync 削毁生产 venv（Claude 环境事故，DSH 原地手术修复；铁律：生产服务运行中禁止动 .venv）** | `troubleshooting/2026-08-31-uv-sync-venv-damage.md` |
| **尾盘宝空手事故（14:34 快照双源超时→0只锁定；网络恢复后删锁重生成 10 只成功）** | `troubleshooting/2026-09-01-tail-snapshot-timeout.md` |
| **task13 P2 income「period 批量」假设不成立（外部 API 能力必须实测；改码省成本前等价验证 + 验收亲验覆盖外部依赖）** | `troubleshooting/2026-09-09-task13-p2-income-tier.md` |
| **Windows os.kill(pid,0) 探活语义错误（CTRL_C_EVENT==0 = 发 Ctrl+C；P0 自杀路径封堵）** | skill 排障表（L221） |
| canvas 颜色 CSS 变量不适用（KlineChart 用 token hex 映射） | `troubleshooting/2026-08-31-design-a-canvas-svg-color.md` |

### 进化依据

| 主题 | 文件 |
|---|---|
| 早盘宝胜率基准重设为 8-19 起 | `evolutions/2026-08-26-weight-rebase.md` |
| 8-27 进化正常完成（K线补全后 round2，morning稳定） | `evolutions/2026-08-27-evol-complete.md` |
| b19 两级架构启动执行记录（Phase0-4+双核+D6③ 上线） | `evolutions/2026-08-28-two-level-launch.md` |
| 8-29 遗留工作执行（D7 watchdog活性/D3 industry权重/D6① tail_dim/Phase4门槛/Phase5隔离回归） | `evolutions/2026-08-29-d7-d3-d6-leftover.md` |
| 8-30 D8 投资理论落地（情绪闸门/波动率仓位/止损分档+吊灯/E(R)期望值进化） | `evolutions/2026-08-30-d8-theory-batch.md` |

### 排期 / 待办

| 主题 | 文件 |
|---|---|
| 所有延时工作 + 定时工作清单（due_reminder 数据源） | `schedule.md` |
| 两级架构+三功能深度 启动清单（8-28 20:30 执行 ①-⑭） | `briefs/b19_launch_checklist.md` |

## 主题聚合检索（跨类别，按业务关键词快速定位）

> 未来检索时，按下方**业务主题**找相关文件（比按分类更贴近实际问题）。同一主题可能跨 decisions/troubleshooting/evolutions。

| 业务主题 | 相关文件（跨类别） |
|---|---|
| **早盘宝**（预警推送/竞价/胜率/进化） | decisions/morning-evol-rebuild、decisions/three-feature-positioning、troubleshooting/morning-empty、evolutions/weight-rebase、skill 概念板块段 |
| **尾盘宝**（胜率/独立进化/tail_dim/失效） | decisions/three-feature-positioning、troubleshooting/tail-fail-alert、evolutions/2026-08-29-d7-d3-d6-leftover |
| **板块/概念板块数据**（StockBoard/东财/push2delay/缺口） | decisions/datasource-research、troubleshooting/em-push2delay、troubleshooting/board-market-empty、troubleshooting/screener-industry-empty |
| **断网/数据缺失**（K线补拉/进化保护/多源容错） | troubleshooting/disconnect-evol-protect、evolutions/evol-complete |
| **终极策略/进化闭环**（两级架构/master/权重/复盘展示） | decisions/two-level-arch、decisions/evolution-philosophy、decisions/three-feature-positioning、briefs/b18 |
| **推送/微信**（双通道/SYSTEM路径/复盘缓存） | troubleshooting/weixin-system-path、troubleshooting/review-cache-push、troubleshooting/review-datasource |
| **复盘**（报告/数据源/手机推送/缓存） | troubleshooting/review-datasource、troubleshooting/review-cache-push、decisions/three-feature-positioning |
| **算法/流程**（排期/定时/延时） | schedule、decisions/memory-design |
| **环境事故/venv**（uv sync 削包/锁文件/原地修复） | troubleshooting/uv-sync-venv-damage、troubleshooting/plugin-install |
| **协同/记录纪律**（落库闭环/双同步/验收 ✅ 标记） | decisions/obsidian-collab-discipline、skill obsidian-collab |
| **工具/依赖选型**（插件调研/不引入记录） | decisions/plugin-research、decisions/mem0-evaluation |

> 原始完整记录见 `G:\workagent1\stock-tool\briefs\b17_morning_evol_rebuild.md`（B17 变更记录），本目录为其要点归档。
