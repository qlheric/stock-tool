# stock-tool 记忆库索引（INDEX）

> 本目录是 stock-tool 的**长期记忆库**：持续积累"数据内容 + 思考过程"，供 AI（本 agent / claude code）在后续决策、排障、进化时检索复用。
> 新增内容时：按类别在对应子目录追加记录（带 frontmatter），并同步更新本索引。规则详见 `~/.dsh/skills/stock-tool/SKILL.md` 的"记忆库"节。
>
> **唯一权威 = 仓库侧本文件**（`G:\workagent1\stock-tool\knowledge\INDEX.md`）；Vault 镜像逐字同步
> （`scripts\sync_knowledge_mirror.py` 的 `ROOT_ONE_WAY` 含 `schedule.md` + `INDEX.md`，2026-09-14 立）。
> **路径口径（两侧目录结构不同，别找错地方）**：`decisions/` `troubleshooting/` `evolutions/` 两侧同路径；
> **`briefs/` 在仓库侧是 `stock-tool\briefs\`（knowledge 的上一级）**，在 **Vault 侧是 `knowledge\briefs\`** —— 本表统一用 briefs 前缀 + 文件名书写。
> **2026-09-14 并集合并**：本文件由「仓库侧 + Vault 侧两份 INDEX」并集合并而成，并补齐了当时**两侧索引都漏收的 18 份文件**（见文末「变更记录」）。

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
| **阈值任务回放校准规则（2026-09-03 固化 · 团队规则）**：阈值/参数类任务必须带回放校准，4 步 SOP + 数据源「能历史回放 vs 只能盘中实时」清单 | `decisions/2026-09-03-replay-calibration-rule.md` |
| **Beta 3 里程碑决策（2026-09-05 老大定）**：进入条件、含义与动作清单 | `decisions/2026-09-05-beta3-milestone.md` |
| **多 AI 协作架构优化方案 v2（现状图/业界对照/审计问题/分级优化/待拍板项）** | `decisions/2026-09-06-collab-architecture-v2.md` |
| **Obsidian 长期记忆架构优化方案 v2（分层图/业界对照/审计问题/分级优化）** | `decisions/2026-09-06-memory-architecture-v2.md` |
| **自动化健康看板需求规格 v1**：战报新增「自动化健康区」，量化轮询/派单/值班流畅度（"无监控=影子自动化"） | `decisions/2026-09-06-automation-health-dashboard.md` |
| **财务因子 IC 结果驱动的 E2 因子策略决策（5A：短线不配权/量价补位/显著性门槛制度化/毛利率反向观察）** | `decisions/2026-09-09-financial-factor-ic-gate.md` |
| 🔴 **价格复权口径（数据红线，影响全部因子/回测结论）**：`kline_daily.close` 是「前复权快照 + 裸价追加」**混合序列** ⇒ 收益率一律 `Π(1+pct_chg/100)`，**禁 `close` 比值**；`adj_factor` 恒 1.0 是死列 | `decisions/2026-09-11-price-caliber-adjustment.md` |
| **影子链路（`shadow_pick` / 三新列）生产库写入授权**（含 `calc-20260911.log` 被误删的留痕） | `decisions/2026-09-11-shadow-table-prod-authorization.md` |
| **胜率攻坚三件套**（低量能方向 + 环境四态闸门 + 固定止损/无止盈；含分段样本外与参数敏感性证据） | `decisions/2026-09-11-winrate-methodology.md` |
| **生产库写入授权登记表**（根治"谁有权写生产库"无表可查；P0 越界举报定案＝写入者是我方自建 command 任务） | `decisions/2026-09-12-prod-write-authorization-register.md` |
| **生产库写入授权书·第 2 号**（补正 #1 扩池写 `financial_factor` / #5 每日 WAL 收缩） | `decisions/2026-09-12-prod-write-authorization-2.md` |
| **三线口径唯一真源 = `trading_style.py`**（发现并处置「第三套自造分组」） | `decisions/2026-09-12-three-line-caliber-single-source.md` |
| **生产重启授权路径登记**（watchdog 自愈 = **设计内授权**；不许手工 kill；重启后必亲验 health/日志/任务数） | `decisions/2026-09-14-prod-restart-authorization-paths.md` |
| **Windows 自动更新（放行 + 盘中禁重启）** —— 活动时间 08:00→02:00 已覆盖盘中、残余 02:00 后窗有 `StockPulseWatchdog` 兜底（**补登记**：2026-09-19 DSH 发现该件在盘未入索引＝检索盲区，本行补） | `decisions/2026-09-18-windows-update-active-hours.md` |
| **员工通道不切 PowerShell 7**（老大 2026-09-19 拍板「不换」）—— DSH 交互 shell 已是 PS7 7.6.6；生产 `.ps1` 与员工通道**维持 5.1**；连带口径「本机装了 X ≠ 你的通道能用 X」 | `decisions/2026-09-19-no-switch-channels-to-ps7.md` |
| **本机提权与存储口径**（老大 2026-09-19：**sudo 不开** —— 本机是多 agent 宿主、提权面从紧；**开发者模式开**且实测生效；**Dev Drive 不建**） | `decisions/2026-09-19-host-privilege-posture.md` |
| **老大型纳入 soft_cap 的公示文字纠偏**（老大 2026-10-27 复核「纳入」⇒ 复核发现 **v2.4.8（09-14 已拍板并落改）早已生效** ⇒ **公式不动**，只清那句没随 v2.4.8 同步、被每日战报复制 13 天的「在册待拍板」旧公示；评分器 v2.4.19；独立复核五项全通过） | `decisions/2026-10-27-老大型soft_cap公示纠偏-dsh.md` |
| **未实现功能 / 可增加功能 / 后续计划盘点**（2026-11-06：按 6 份计划件 + schedule.md + 12 件原型 + 生产库活接口逐条核实；未实现 20 项、可增加 7 项、三阶段时间轴、4 项待拍；**关键判据＝「页面在」≠「数据在」**，4 条 L1 原型实测零 fetch、红客 L0 整屏未挂载） | `decisions/2026-11-06-未实现功能与后续计划盘点-dsh.md` |
| **必胜执行层止损 −8% → −5%（老大拍板）**（原 -8 硬编码、无实测依据且 v3 判过拟合；改取三件套锁档真源 `stop_for_line("long")`=−5%；不重启生效、历史行不篡改；保留意见：60 日档无实测止损值） | `decisions/2026-11-06-必胜执行层止损-8改-5-拍板-dsh.md` |
| **周末新闻总结件（周日 21:00 · 一周一份）**（老大 11-08 纠正：周日晚上出而不是周六、也不是每天一份；纯本地零额度脚本 `weekend_news_digest.py`，6 条主线分组 + 市场上下文，落 vault + PushPlus） | `decisions/2026-11-08-周末新闻总结件-落地-dsh.md` |
| **战报生成器重建（老大拍板「重新生成」）**（原 `scoreboard.py` 随 `G:\work1` 消失 ⇒ 11-11~11-20 断更 10 天；新主链 `scripts/scoreboard_rebuild.py` 从生产库直出，failsafe 改指，已补齐 10 份；团队评分段待恢复不编分） | `decisions/2026-11-21-战报生成器重建-dsh.md` |
| **策略失效警戒（每次监听必跑）**（旧策略对照组连续 3 日 5 日胜率<15% 即点名；只报不停，因对照组 2026-10-28 口径不许停；口径滞后约 5 交易日属特性） | `scripts/watch_failing_strategies.py` + 交接 §七.4 |
| **价值精选失效归因**（触发警戒后归因：非「追高被套」，而是「价值陷阱」——169 只未涨停价值票 5 日均 −4.52%/胜率 19.5%，行业集中于化纤/铝/食品 vs 市场热点在元器件/汽配/软件） | `decisions/2026-11-26-价值精选失效归因-dsh.md` |
| **阶段有效性标注**（老大拍板「加」：后端 stage_validity + `/evolution/stage-validity` + 战报段 + 进化仪表盘横幅；判据=阶段级警示+策略级绝对警戒，不做全员低效伪分档；**需重启后端生效**） | `decisions/2026-11-26-阶段有效性标注-dsh.md` |
| **情绪减半仓回测与阴性对照**（表面 +3.21pp，但无条件减半对照证明 83% 来自「减仓」、情绪信号仅 +0.55pp ⇒ 不采纳；情绪的真价值在开仓闸门而非持有期） | `decisions/2026-12-10-情绪减半仓回测与阴性对照-dsh.md` |
| **量化本质与个人可行路径（外部调研）**（量化=把四类系统性差工程化变现；个人战场在低频/小容量/深度研究；A股摩擦 16-35bps；LLM 的价值是把非结构化世界翻译成可检验假设；三条路径+五条工程纪律） | `decisions/2026-11-27-量化本质与个人可行路径-调研-dsh.md` |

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
| canvas 颜色 CSS 变量不适用（KlineChart 用 token hex 映射） | `troubleshooting/2026-08-31-design-a-canvas-svg-color.md` |
| **尾盘宝空手事故（14:34 快照双源超时→0只锁定；网络恢复后删锁重生成 10 只成功）** | `troubleshooting/2026-09-01-tail-snapshot-timeout.md` |
| 插件市场安装三层坑（市场 clone 走 SSH 无 key / 插件 source 是 HTTPS / 市场格式与安装顺序） | `troubleshooting/2026-09-02-plugin-marketplace-ssh-mirror.md` |
| **9-04 断网 + 调度停摆**：DNS 级断网 → 盘中重试风暴堵死线程池 → 14:30 尾盘宝错过；watchdog 15:02:33 判 alive 过期 5253s 自动重启（**任务19 的事故背景**） | `troubleshooting/2026-09-04-network-outage-scheduler-stall.md` |
| **8765 死亡循环事故**：uvicorn 每次启动后 2~6 分钟被优雅关闭（非崩溃非强杀），watchdog 反复拉起；当日 K 线仅 818/5550 | `troubleshooting/2026-09-07-8765-restart-loop.md` |
| 锁语义统一复盘（任务19 第④项：三类锁语义对照与失效机制） | `troubleshooting/2026-09-07-lock-semantics-review.md` |
| **timer 引擎三缺陷根因定位**（孤儿执行/status 卡 running、pause-resume 假恢复、session id 同秒冲突 + ASCII slug patch 丢失 + timeout 语义）→ 修复方案就绪 | `troubleshooting/2026-09-08-timer-engine-rootcauses.md` |
| **task13 P2 income「period 批量」假设不成立**（外部 API 能力必须实测；改码省成本前等价验证 + 验收亲验覆盖外部依赖） | `troubleshooting/2026-09-09-task13-p2-income-tier.md` |
| **Windows `os.kill(pid,0)` 探活语义错误**（CTRL_C_EVENT==0 = 发 Ctrl+C；P0 自杀路径封堵） | skill 排障表（L221） |
| **DSH 插件体检（运行时可核版）**：启用 ≠ 能用；不能用的看是否需按桌面端版本更新 | `troubleshooting/2026-09-11-dsh-plugin-audit.md` |
| **❗「写了但没挂路由 = 不可达」**：E3Dashboard 473 行全在位却零引用 ⇒ 前端验收必须含"可达性四件"；**+ 无 UAC 重载后端通道**（回拨 `scheduler_alive.txt` mtime → StockPulseWatchdog 自愈，含 30 分钟冷却坑）；③视觉复核与 DOM 文本断言互为盲区 | `troubleshooting/2026-09-11-frontend-unreachable-and-nouac-reload.md` |
| **SQLite/WAL 可复跑实验**：只有 TRUNCATE 落文件；长读快照**阻塞 checkpoint**；长读事务**看不到新提交**（同表同时刻 50 vs 150 行）⇒ 排查"WAL 只涨不落/两次读数不一致"的顺序 | `troubleshooting/2026-09-11-sqlite-wal-lab.md` |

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
| 所有延时工作 + 定时工作清单（due_reminder 数据源 · **唯一权威**） | `schedule.md` |
| 两级架构+三功能深度 启动清单（8-28 20:30 执行 ①-⑭） | `briefs/b19_launch_checklist.md` |

## 主题聚合检索（跨类别，按业务关键词快速定位）

> 未来检索时，按下方**业务主题**找相关文件（比按分类更贴近实际问题）。同一主题可能跨 decisions/troubleshooting/evolutions。

| 业务主题 | 相关文件（跨类别） |
|---|---|
| **早盘宝**（预警推送/竞价/胜率/进化） | decisions/morning-evol-rebuild、decisions/three-feature-positioning、troubleshooting/morning-empty、evolutions/weight-rebase、skill 概念板块段 |
| **尾盘宝**（胜率/独立进化/tail_dim/失效） | decisions/three-feature-positioning、troubleshooting/tail-fail-alert、evolutions/2026-08-29-d7-d3-d6-leftover |
| **板块/概念板块数据**（StockBoard/东财/push2delay/缺口） | decisions/datasource-research、troubleshooting/em-push2delay、troubleshooting/board-market-empty、troubleshooting/screener-industry-empty |
| **断网/数据缺失**（K线补拉/进化保护/多源容错） | troubleshooting/disconnect-evol-protect、evolutions/evol-complete、troubleshooting/2026-09-04-network-outage-scheduler-stall |
| **终极策略/进化闭环**（两级架构/master/权重/复盘展示） | decisions/two-level-arch、decisions/evolution-philosophy、decisions/three-feature-positioning、briefs/b18 |
| **推送/微信**（双通道/SYSTEM路径/复盘缓存） | troubleshooting/weixin-system-path、troubleshooting/review-cache-push、troubleshooting/review-datasource |
| **复盘**（报告/数据源/手机推送/缓存） | troubleshooting/review-datasource、troubleshooting/review-cache-push、decisions/three-feature-positioning |
| **算法/流程**（排期/定时/延时） | schedule、decisions/memory-design、decisions/2026-09-03-replay-calibration-rule |
| **环境事故/venv**（uv sync 削包/锁文件/原地修复） | troubleshooting/uv-sync-venv-damage、troubleshooting/plugin-install |
| **协同/记录纪律**（落库闭环/双同步/验收 ✅ 标记） | decisions/obsidian-collab-discipline、skill obsidian-collab |
| **工具/依赖选型**（插件调研/不引入记录） | decisions/plugin-research、decisions/mem0-evaluation、troubleshooting/2026-09-02-plugin-marketplace-ssh-mirror |
| **胜率攻坚三件套**（方向/环境闸门/退出规则 + 参数锁档 + 样本外证据） | decisions/2026-09-11-winrate-methodology、`backend/app/services/{regime_service,direction_filter,exit_rules}.py`、scripts/dsh_{combo_oos_validate,combo_sensitivity}.py |
| **前端可达性/仪表盘 v2**（E3 挂载/验收脚本/无 UAC 重载/视觉+文本双验） | troubleshooting/2026-09-11-frontend-unreachable-and-nouac-reload |
| **SQLite/WAL 运维**（文件不收缩 / checkpoint 模式 / 快照隔离导致读数不一致） | troubleshooting/2026-09-11-sqlite-wal-lab |
| **数据红线/口径**（复权/三线真源/生产库写入授权） | decisions/2026-09-11-price-caliber-adjustment、decisions/2026-09-12-three-line-caliber-single-source、decisions/2026-09-12-prod-write-authorization-register |
| **协作架构/看板/记忆分层**（v2 方案与自动化健康） | decisions/2026-09-06-{collab,memory}-architecture-v2、decisions/2026-09-06-automation-health-dashboard |
| **timer/调度引擎**（孤儿执行/假恢复/停摆自愈） | troubleshooting/2026-09-08-timer-engine-rootcauses、troubleshooting/2026-08-28-scheduler-stall、troubleshooting/2026-09-04-network-outage-scheduler-stall |

> 原始完整记录见 `G:\workagent1\stock-tool\briefs\b17_morning_evol_rebuild.md`（B17 变更记录），本目录为其要点归档。

### briefs 历史批次（8-15 建仓期 b1–b16 · 原始提案/记录，非知识库正文）

> 位置：仓库侧 `G:\workagent1\stock-tool\briefs\`（Vault 侧 `knowledge\briefs\`）。以下为更早期批次存档，检索时按名直取。

| 文件 | 主题 |
|---|---|
| `briefs/b1_seat_map.md` | 席位图 |
| `briefs/b2_finance_risk.md` | 财务风控 |
| `briefs/b3_zt_pools.md` | 涨停池 |
| `briefs/b4_unlock.md` | 解禁 |
| `briefs/b5_pledge.md` | 质押 |
| `briefs/b6_ztpool_ui.md` | 涨停池 UI |
| `briefs/b7_knowledge.md` | 知识库 |
| `briefs/b8_journal.md` | 日志/流水 |
| `briefs/b9_stock_card.md` | 股票卡 |
| `briefs/b10_plan_odds.md` | 赔率计划 |
| `briefs/b11_position_signal.md` | 持仓信号 |
| `briefs/b12_emotion_upgrade.md` | 情绪升级 |
| `briefs/b13_environment.md` | 环境（市场态） |
| `briefs/b14_money_effect.md` | 赚钱效应 |
| `briefs/b15_loss_attribution.md` | 亏损归因 |
| `briefs/b16_monitor_env.md` | 监控环境 |
> `briefs/` 路径口径见文首：**仓库侧 `stock-tool\briefs\`（knowledge 上一级）／Vault 侧 `knowledge\briefs\`**。

## 变更记录（本索引自身的改动）

- **2026-09-14（DSH · 派单 `20260914-1648-dsh-knowledge-mirror-root-gap`）并集合并**：两侧 INDEX 双向漂移（仓库独有 5 类条目：财务因子 IC / task13-P2 / `os.kill` 探活 / canvas 颜色 / 胜率攻坚三件套；Vault 独有 3 类：timer 引擎三缺陷 / 前端可达性 v2 / SQLite-WAL），且**两侧索引都漏收 18 份在盘文件** ⇒ 本次：① 取**并集**（两侧条目全留，按类别归位）② **补齐 18 份漏收文件**的行（检索盲区清零，判据：磁盘文件 − 索引 = 0）③ 加**路径口径**（briefs 两侧位置不同）④ 定**唯一权威 = 仓库侧**（`ROOT_ONE_WAY` 含 `INDEX.md`）。
- 学习条目（原 Vault 侧独有的日志，按原样保留）：2026-09-05：References/bree-scheduler-architecture.md（wb 自学，调度器架构对照）+ References/量化技能自学笔记-2026-09-05.md（Claude 自学）+ How-To/bullet图与BackstopJS速查.md（豆包自学，E3 可视化）
- 2026-09-05（14:3x 续）：References/mermaid-cli-quickref-workbuddy.md（wb 装机实战，mmdc 自用）+ References/pandoc-quickref-workbuddy.md（wb 装机实战，Pandoc md→docx）+ Drafts/2026-09-05-c-bree-2-scheduler-listener-eval-workbuddy.md（C-bree-② 评估，待 DSH 拍板 P1/P2）+ Drafts/2026-09-05-automation-cleanup-draft-workbuddy.md（9 条 automation 处置草稿，12 问待批）
- 2026-09-06：References/协作与记忆架构文献调研-2026-09-06.md（DSH 自学 → 架构 v2 两方案 decisions/2026-09-06-{collab,memory}-architecture-v2.md）+ References/agent可观测性与评估体系调研-2026-09-06.md（DSH 自学 → 健康看板规格 v1.1）+ References/财务因子工程-学习笔记-claude-2026-09-06.md（Claude 学习，任务13 口径清单）+ How-To/金融图表选型速查-2026-09-06.md（豆包学习 → doubao-design v0.2 §六，E3 三线仪表盘选型）
- 2026-09-08：troubleshooting/2026-09-08-timer-engine-rootcauses.md（DSH 空闲自学：dsh-timer-agent 0.6.0 源码精读，三缺陷根因+修复方案，复盘 P2 治本依据）
- 2026-09-11（03:0x 前端上线）：troubleshooting/2026-09-11-frontend-unreachable-and-nouac-reload.md（**①「写了但没挂路由 = 不可达」**；**②无 UAC 重载后端代码的通道**，含 30 分钟冷却坑；**③视觉复核与 DOM 文本断言互为盲区**）+ `Pending-Review/2026-09-11-e3-dashboard-v2-frontend-dsh.md`（交付件：后端三缺陷 + 前端挂载 + 双负号 + 矩阵实证）
- 2026-09-11（凌晨胜率攻坚）：decisions/2026-09-11-winrate-methodology.md（**三件套决策**）+ `backend/app/services/regime_service.py`·`direction_filter.py`·`exit_rules.py`（**24 单测全过**）+ scripts/dsh_combo_{oos_validate,sensitivity}.py（可复跑）——**结论：追涨方向两段样本外均巨亏（累计 −85%/−56%），换方向+闸门+止损后波段线/长线线三条件达标，短线线胜率差 2.1pp**
- 2026-09-11（16:5x DSH 空闲自学）：troubleshooting/2026-09-11-sqlite-wal-lab.md（**可复跑实验**）+ `scripts/dsh_sqlite_wal_lab.py`（三组实验）+ `scripts/dsh_wal_limit_check.py`（根治回归）
