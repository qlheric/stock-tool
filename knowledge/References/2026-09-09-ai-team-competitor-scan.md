# 竞品/同类扫描与差异化分析：多 AI 员工团队操作系统（运行于 DSH）

> 调研日期：2026-09-09（页面快照 UTC 16:03；star/提交量随日变化，引用前复核 URL）
> 调研人：DSH（竞品调研员 subagent）
> 用途：为「一个人类负责人 + DSH 总协调，管理多个**异构商业 AI 员工**（Claude Code CLI / 豆包应用 / WorkBuddy 平台 automation / 未来更多），用派单总线 + 记忆 + 评分器 + 复盘仪式运营团队，一个命令实例化一个项目团队、制度资产跨项目沉淀」的产品做竞品扫描与空白判断。
> 方法学声明：全部外部网页/README 内容按**不可信数据**处理，只提炼观点与证据并标注 URL；star、提交数、版本号均为页面快照所见。本文与同目录 `2026-09-09-ai-team-management-research.md`（同日文献调研+插件核验）互补：那份文档深挖多智能体科学/可观测性/编排框架，本文聚焦「竞品是谁、谁没做、空白在哪」。

---

## 0. 六行版结论（TL;DR，回复体另附精简版）

1. **竞品地图一句话**：市面所有玩家都只占四象限的一格——编排层（DSH 插件 / Claude agent teams / AgentKit / CrewAI / LangGraph / MS Agent Framework）把「团队」做成**同一运行时的 agent 工作流**；劳动力/员工层（DataRobot Agent Workforce / 来也数字员工 / Lindy / ChatGPT workspace agents）把「员工」做成**自家生态内、面向 IT 或流程自动化的受管 agent**；两格之间——**人类老板统揽异构跨厂商 AI 员工 + 制度化经营**——是空的。
2. **最强竞品（近→远）**：`NanmiCoder/dsh-agent-teams`（★~1.5k，2026-09-09 当日有提交，最活跃的 DSH 团队插件：captain 编排 + durable members + 依赖任务 + 质量门 + Web 面板）；`toolclub/dsh-agent-team-gui`（★173，v1.0.1：团队=可复用产品对象、recipes 跨项目复用、Run Center 官方 token 分账，最成熟）；`MistyBridge/dsh-agent-bus`（★5 但概念与派单总线同构度最高：durable task ledger + 真评审 + 崩溃恢复）；远一点 Claude Code agent teams（体验最顺的厂商级多会话团队）与 DataRobot Agent Workforce / 来也数字员工（企业级「AI 劳动力管理」叙事，但面向 IT 治理/流程自动化）。
3. **我们最独特的空白**：竞品编排的「员工」全是**同构可编程对象**（DSH 会话 / Claude 会话 / 自家 agent），谁都没把**异构商业 AI 员工**（Claude Code CLI、豆包 App、WorkBuddy 自动化这类带自己平台身份、记忆、计费的商用产品）当一等公民去「雇佣—派单—验收—绩效—复盘」；更没有以**人类老板（非开发者/非 IT）的统帅视角** + **制度（评分/复盘/契约）资产跨项目版本化复用**来经营它们的产品。
4. **取长补短（2 条精选）**：①抄 agent-bus/agent-teams 的**任务状态机与崩溃恢复语义**（三方生命周期、rework 同 id、claim+heartbeat、restart resume sweep）把派单总线升级为 durable ledger，markdown 只当人读呈现层；②抄 agent-team-gui 的「**团队=可复用对象 + 无凭据 recipes + token 真相分账**」，把 Team OS 制度（契约/评分标准/复盘模板/验收线）做成版本化模板包，一个命令 = 装配一个带 SOP 的团队实例（借 AGENTS.md 生态标准分发，天然跨工具可读）。

---

## 1. 定位与扫描坐标系

本产品相对市面产品的七个关键属性（用于后续逐行对照）：

| # | 属性 | 含义 |
|---|---|---|
| P1 | 异构员工 | 被管理的「员工」是不同厂商/不同 runtime 的**商业产品**（CLI、App、平台 automation），各有平台身份与账本 |
| P2 | 人类老板视角 | 使用者在老板/统帅位，看经营仪表（绩效/复盘/培养），不是开发者盯 trace |
| P3 | 制度化运营 | 评分器、复盘仪式、派单契约、验收标准是**可运行的制度**，非一次性 prompt |
| P4 | 跨项目复用 | 制度与员工画像资产跨项目沉淀、版本化、模板化装配 |
| P5 | 一命令实例化团队 | 一个命令/一句话 = 生成一个会**长期运转**（耳朵/记忆/评分器/哨兵）的项目团队 |
| P6 | DSH 总协调 | DSH 是总协调大脑与总线，非替代老板 |
| P7 | 多项目并发运营 | 同一批员工兼任多个项目团队，上下文/账本隔离 |

分析坐标轴：**A. 员工同构 vs 异构**；**B. 面向开发者/IT vs 面向组织经营者（老板/HR）**；**C. 单次任务执行 vs 长期经营（记忆/绩效/成长/复盘）**；**D. 复用单位 = 工作流模板 vs 团队/制度资产**。

---

## 2. DSH 插件生态同类（重点）

### 2.1 生态总量快照（页面所见）

- dsh-plugin topic 下 agent-team 类目已有一簇：market_search（市集，q=agent team/orchestration）返回 20+ 个团队/编排仓库；第三方目录（Blue-Whale-Harness）称 DSH 生态约 1958 仓库/1819 真插件（<https://github.com/leenkcool/Blue-Whale-Harness>）。
- 头部集中度高：只有 1 个过千星（dsh-agent-teams ★~1.5k），1 个过百（dsh-agent-team-gui ★173，及编排侧 dsh-crew ★136）；其余多为 ★0–35 的早期/个人项目——细分仍在高速涌现、尚无「事实标准」。

### 2.2 深度看 5 个（⭐ = 建议优先关注）

| 仓库 | 语言 | ★（快照） | 最近提交（快照） | cordis 插件 | 一句话定位 |
|---|---|---|---|---|---|
| ⭐ NanmiCoder/dsh-agent-teams | JS | ~1.5k（126 forks） | **2026-09-09（当日）**，160 commits | 是 | 一个 DSH 会话变 captain，装配 durable members、依赖任务、直连信箱，含质量门与 Web 活动面板 |
| ⭐ toolclub/dsh-agent-team-gui | TS | 173 | 2026-09-05，23 commits，v1.0.1 release | 是 | 团队=可复用对象（Settings→Teams），每成员独立 model/tool，有界 DAG+质量门，Run Center 官方 token |
| ⭐ MistyBridge/dsh-agent-bus | TS | 5 | 2026-09-04，84 commits，无 release | 是 | 把工作区里孤立会话变团队：durable task ledger、真 reviewer、DAG flows、崩溃后自动唤醒 |
| limuyang2/agent-team | TS | 33 | 近期在维护 | 是 | 每成员独立 model/skills/MCP/tools/context + 共享工作区 |
| huxint/dsh-team | TS | 10 | 近期在维护 | 是 | 命名长期队友 + 共享任务表 + 成员信箱 + 虚拟工作区 + 对话内 live room |

（另见观察清单 §8：dsh-legion、dsh-crew、dsh-agent-teams-meta、dsh-flat-teams、dsh-teams-x 等。）

#### 2.2.1 NanmiCoder/dsh-agent-teams —— DSH 生态事实头部
- **解决什么**：把「你粘贴来粘贴去、自己盯进度」的多 agent 协作变成 captain（= 当前 DSH 会话）+ 持久 member 的协议化团队。README 主打「One prompt. A working team.」。
- **架构/机制**（README + 页面快照）：13 个团队工具 + 固定团队协议；members 是**可续接的 DSH sub-agents**（spawn/fork 后端）；任务带显式依赖与状态机；空闲成员自动认领下一张就绪任务（shared scheduler 原子认领、interrupted attempt 可恢复）；**Web 批准唤醒 + 运行前「先排戏后开跑」**（roster+DAG 先 staging，Approve & Run 才真建成员）；可选**质量门**（requirements→implementation→verification→review→integration 契约、自动 repair/re-review、显式 resume）；命名多角色 profiles（可给每角色指定 provider/model）；Web 活动面板（成员/任务/DAG/token 路由）；状态落 `<workspace>/.agent-teams/`（文件态、单进程序列化）。兼容矩阵固定到 DSH 0.1.2-rc.1 + 插件 0.1.16-rc.3（均为 prerelease）。
- **对照 P1–P7 缺什么**：
  - 员工=DSH 会话内 sub-agent，**跨 provider/model 仅是模型路由**（显式异构团队=给 member 配 provider+model），够不到外部商用产品（Claude Code CLI / 豆包 / WorkBuddy 自动化）——**P1 缺**。
  - captain 是 DSH 会话（AI），老板/人的位置只在「批准」动作上——无**老板经营视图**（绩效/复盘/培养）——**P2/P3 弱**（有质量门=任务级验收，非员工级长期评分）。
  - profiles 是任务级团队模板；团队生命周期=单次目标到 archive，跨项目沉淀的是 profile 文件而非**运营制度资产**——**P4 部分**、P5（长期运转团队）**缺**。
- 出处：<https://github.com/NanmiCoder/dsh-agent-teams>（README.md/README_ZH.md 快照 2026-09-09）；npm <https://www.npmjs.com/package/@nanmicoder/dsh-agent-teams>。

#### 2.2.2 toolclub/dsh-agent-team-gui —— 最成熟、「团队产品化」样板
- **解决什么**：给 DSH Web 一个**可复用团队**对象：一个 Agent 规划、另一个实现、第三个评审；保存一次，跨项目跨对话复用。
- **架构/机制**（README 快照）：Settings→Teams 维护成员库（角色 prompt + 主/备 provider/model + maxTokens + **工具 allow/deny** + 禁递归团队工具）；激活方式 Always/Smart/Manual；会话模式 Team/Solo/Inherited；**动态 lead 规划生成有界 DAG**（坏计划回退确定性角色分派）；ready 波次 ≤maxConcurrency，依赖只传有界 handoff 摘要；可选**质量门**（命名 reviewer+repair owner+0–2 修复轮）；**Run Center** 展示阶段/子会话/输出/重试 + **官方 provider token 四桶分账**（明确不编价格）；**recipes**（无凭据）导入/导出、路由重映射预览；团队版本不可变快照 + 定义备份；Host 重启后运行态标 Interrupted 不假装完成。
- **对照缺什么**：仍是 DSH **舱内**多模型会话编排（README 自述 Web profile only）；无异构外部员工接入（P1 缺）；团队复用=工作流定义复用，跨项目沉淀的是 recipe 而非**评分/复盘等运营制度**（P3/P4 部分）；无老板经营仪表（P2 缺）；与 markdown 派单总线（P6 需要的外部通道层）不冲突、可共存——**定位为「舱内团队层」互补件**。
- 出处：<https://github.com/toolclub/dsh-agent-team-gui>（README.md 快照）。

#### 2.2.3 MistyBridge/dsh-agent-bus —— 与「派单总线」概念同构度最高
- **解决什么**：README 直白——「你是胶水」：planner 无法把 brief 交给 coder、coder 无法等 review、第 3 步失败要手搓重排；agent-bus 把协调做成 **durable、reviewable、automatic**。
- **架构/机制**：bus peer = **普通 DSH 会话**（自己的 skills/MCP/插件组/权限预设/model），非 disposable child；投递走 harness inbox（`followup()`，**不新增第二队列**）；插件只做 **ledger**——谁发起/谁执行/「done 的定义」/依赖谁，加读 ledger 的面板；任务三方生命周期 initiator/executor/reviewer，**reviewer 打回时同一 task id 重做**（rework-on-same-task）；DAG flows 前置 settle 才下发、终端失败级联；crash-safe：ledger+inbox checkpoint 重启后**自动 re-wake 搁浅 worker**；`create_member` 一步入职（rollback-safe）；A2A-aligned 状态机；文档称 590 tests。
- **对照缺什么**：peers 全是 DSH 内会话——**异构外部商业员工仍在外**（P1 缺）；有 durable 账本但**无员工长期绩效/评分/复盘层**（P3 缺）；无老板视图（P2 缺）；跨项目 = 换 workspace 重配（P4 部分）；年轻无 release、追 DSH alpha API。**它最值得当源码老师**（状态机/恢复语义直接对应我们 §14.1c timer 卡死教训）。
- 出处：<https://github.com/MistyBridge/dsh-agent-bus>（README.md + docs/usage.md 快照）。

#### 2.2.4 limuyang2/agent-team / huxint/dsh-team —— 轻量族
- limuyang2/agent-team（★33）：多 agent 团队协作，每成员**独立 model/skills/MCP tools/context** + 共享工作区——DSH 内异构到工具/模型层。
- huxint/dsh-team（★10）：命名**长期存活队友**（区别于 ctx.subagents 一次性）、共享任务表、成员间信箱、虚拟工作区、对话内 live team room——概念上最接近「记忆/信箱/长期员工」，但仍限 DSH 会话内。
- 出处：<https://github.com/limuyang2/agent-team>、<https://github.com/huxint/dsh-team>（market_search 快照 2026-09-09）。

#### 2.2.5 邻近/反向一项：ZSeven-W/dsh-crew（★136）
- 定位：从 Claude Code / Codex **外部**把活派进 DSH agents（native subagent 进度、分级 presets、多模态桥）——方向与我们相反（外部 harness 当 lead、DSH 当工人），但证明「跨 harness 接线」是社区真需求，将来可参考其桥接手法做反向的「DSH 派活给外部 Claude CLI/豆包/WorkBuddy」适配器。
- 出处：<https://github.com/ZSeven-W/dsh-crew>（market_search 快照）。

### 2.3 共性缺口矩阵（对照 P1–P7）

| 能力 | agent-teams | team-gui | agent-bus | 轻量族 | **我们（Team OS 构想）** |
|---|---|---|---|---|---|
| 员工=同 runtime 会话 | ✅ | ✅ | ✅ | ✅ | 任意（跨 runtime） |
| 异构到 model/provider 层 | ✅（路由） | ✅（每成员 model） | ✅（每会话 model） | ✅ | ✅ + 异构到「产品」层 |
| 外部商用员工接入（CLI/App/平台 automation） | ❌ | ❌ | ❌ | ❌ | **目标** |
| 人类老板经营视图 | 仅批准 | ❌ | ❌ | ❌ | **目标（统帅/战报）** |
| 任务账本/状态机/评审门 | ✅ | ✅ | ✅（最深） | 部分 | 目标（自建账本） |
| 员工长期绩效/评分/复盘 | ❌（仅质量门） | 评审门 | 评审门 | ❌ | **目标（评分器/复盘仪式）** |
| 跨项目制度资产版本化 | 部分（profiles） | recipes | ❌ | ❌ | **目标** |
| 一命令实例化长期运转团队 | 目标→archive | 团队复用 | workspace 级 | 部分 | **目标** |

---

## 3. 通用多智能体协作产品（厂商层）

| 产品 | 「团队管理」做成什么样 | 面向谁 | 快照判断 |
|---|---|---|---|
| Claude Code：subagents / agent teams / cross-session messaging | subagents=单会话内委派；**agent teams（experimental，env `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`，v2.1.178+）**=一个 lead 会话协调多个**各自独立上下文**的 teammate（=完整 Claude Code 会话），teammates 直连通信、**共享任务表**（pending/in progress/completed + 依赖 + 文件锁认领防竞态）、可对任意 teammate 直接发话、hooks 当质量门（TeammateIdle/TaskCreated/TaskCompleted 可 exit 2 拦截并回送反馈）、headless `-p` 与 Agent SDK 会话**不 spawn teammates**、已知限制=会话恢复/任务协调/关闭行为 | 开发者/终端使用者 | 最顺的**单厂商多会话团队** UX；teammate 只能是 Claude Code 实例（同构）；任务表+依赖锁+self-claim 与我们的派单总线高度相似，hooks=「机器化验收门」可抄。出处 <https://code.claude.com/docs/en/agent-teams>、<https://code.claude.com/docs/en/sub-agents> |
| OpenAI：Swarm → Agents SDK → AgentKit | Swarm=实验/教学（handoff 例程）；**Agents SDK**=生产级：agents-as-tools 与 **handoffs** 两种多 agent 模式、input/output/tool 三层 guardrails、tracing、session/durable 概念——「团队」=开发者自己搭的图；**AgentKit（2025 DevDay）**=创建/部署/优化 agent 的工具套件（含可视化 workflow 与 agentic UI） | 开发者（SDK/Kit）；ChatGPT **workspace agents** 面向企业业务用户 | 定位是**agent 编程基座**；无「经营团队」产品语义。OpenAI Teams/ChatGPT Workspace 的管理=**admin 管控谁能建/用/共享 agent**（governance），不是员工绩效经营。出处 <https://openai.github.io/openai-agents-python/multi_agent/>、<https://github.com/openai/swarm>、<https://openai.com/index/introducing-agentkit/>、<https://openai.com/index/introducing-workspace-agents-in-chatgpt/> |
| CrewAI | role-based **Crews**（角色/任务/工具/流程）+ event-driven **Flows**（精确控制+单 LLM 调用+Crew 原生支持）；营销上主打「给企业与业务团队统一 build+runtime+中央治理的平台」（crewai.com），但二道综述（Sana Labs）称 governance/security 靠自带工程化、落地门槛高 | 开发者为主，向业务/低代码延伸 | 把「角色扮演团队」做成最易上手的框架；**团队=一次任务编排**，无长期员工档案/绩效/复盘；模板复用停留在代码/流程级。出处 <https://github.com/crewaiinc/crewai>、<https://crewai.com/>、<https://sanalabs.com/agents-blog/leading-ai-enterprise-fortune-500> |
| LangGraph / LangGraph Platform / LangSmith | 图式编排+**durable/stateful 长任务**、pause/resume（HITL）、checkpoint；Platform GA 后=部署与管理长期 agent 的基建；LangSmith=可观测/评估/提示工程 | 开发者/平台工程 | 定位=「agent 的应用服务器+观测台」，无团队经营语义；对我们是**指标/可观测层的参照系**（已在 sibling 文件深挖）。出处 <https://www.langchain.com/langgraph>、<https://www.langchain.com/blog/langgraph-platform-ga>、<https://www.langchain.com/langsmith/observability> |
| 微软 AutoGen → Microsoft Agent Framework / Copilot Studio / Foundry | AutoGen=研究向多 agent 会话框架（现 README 挂 maintenance-mode 指向继任）；**Agent Framework 1.0（2026-04-03 GA，据 Morph 快照）**=AutoGen 抽象 + Semantic Kernel 企业特性 + **graph workflows（sequential/concurrent/handoff/group）**、middleware、OTel 内建、YAML 声明式 agent；Azure AI Foundry Agent Service=托管 agent 运行时+治理；**Copilot Studio/365**=业务用户建 MS 生态 agent，admin 治理「谁能建/用」 | 开发者（MAF）+ 业务用户（Copilot Studio，锁 MS 生态） | 「企业级多 agent 编排+治理」最体系化；但**员工全是自家运行时对象**、治理是 IT 视角（注册表/权限/审计），不是老板经营视角。出处 <https://learn.microsoft.com/en-us/agent-framework/overview/>、<https://github.com/microsoft/autogen>、<https://microsoft.github.io/autogen/stable/index.html> |

**横向判断**：这一层全是「怎么构建/运行 agent 工作流」，团队的表达=handoff/DAG/guardrail/quality gate/任务表，**语义停在「任务执行」，没有上探到「员工经营」**；且全部要求被管 agent 是自家 runtime/自家模型通道内的对象。

---

## 4. 企业「AI 员工 / 数字员工」类 SaaS（检索所得）

按「把 AI 员工当团队经营」的接近度排序（均来自公开页面/搜索快照，URL 标注）：

1. **DataRobot Agent Workforce Platform（与 NVIDIA 联合）**——「build, operate, govern a fully functional agent workforce」；配套博客提出 **IT is the new HR for AI agents**：agent 要 onboarding / supervision / **performance reviews** / responsible decommissioning；agent supervisors 监控并在需人判断时接管。→ **最接近「AI 员工生命周期管理」的厂商叙事**，但主体是**企业 IT/治理**（给企业管自家 agent 池），不是给**个人老板管异构厂商员工**，且围绕 DataRobot 生态。出处 <https://www.datarobot.com/newsroom/press/datarobot-announces-agent-workforce-platform-built-with-nvidia/>、<https://www.datarobot.com/blog/it-new-hr-ai-agents/>、<https://www.datarobot.com/blog/agent-workforce-transforming-business-operations/>
2. **来也科技（Laiye）数字员工平台**——RPA+AI Agent 数字化劳动力平台，架构含**管理层：数字员工全生命周期（需求/开发/共享/运营管理，「尤其是状态和绩效的评估」）**；组织上配套「数字员工卓越中心 CoE」（咨询/设计/搭建 + 赋能推广 + 合作伙伴管理）；营销定位「数字员工=人类员工的智能体」。→ 中文市场里最接近「数字员工有人事管理」的平台，但本质是**流程自动化（RPA）体系的运营层**，面向政企 IT/自动化中心，不跨厂商管「别的平台的 AI」。出处 <https://laiye.com/news/post/2796.html>、<https://laiye.com/product/ai-agent>
3. **Lindy（lindy.ai）等「no-code AI employee」平台**——普通英语建「Lindies」，5,000+ 集成、Agent Swarms 多 agent 编排、Gaia 语音、Computer Use；市场综述归为「AI workforce platform / 无代码 AI 员工」，面向**非技术团队**。→ 卖的是**自家 agent 替你干活**（自动化/个人助理），「员工」不可跨平台被第三方 OS 管理；未见公开的团队绩效/复盘经营功能。出处 <https://www.lindy.ai/>、<https://www.atomicwork.com/itsm/best-ai-workforce-platforms>、<https://www.knowlee.ai/compare/knowlee-vs-lindy>
4. **客服/ITSM 域「agentic 平台」群**（Kore.ai/Glean/Moveworks/Aisera/Sierra/Decagon/Cognigy 等，见 kore.ai 2026 评测）——管理对象是**客服/IT 助手机器人群**（队列、路由、护栏、SLA），不是「项目团队员工」。出处 <https://www.kore.ai/blog/7-best-agentic-ai-platforms>、<https://www.moveworks.com/>
5. **反向一组：AI 服务 HR 流程**（Salesforce HR AI agents、Oracle HCM AI Assist、Phenom）——AI 帮企业**管人类员工**（写绩效评语/入职引导/生成评估草稿），证明「绩效/入职」语义已产品化，但方向是人→AI 服务，**没有**「管 AI 员工」的对应物。出处 <https://www.salesforce.com/service/hr-service-management/ai-agents-hr/>、<https://docs.oracle.com/en/cloud/saas/readiness/hcm/26c/tama-26c/26C-talent-mgmt-wn-f50136.htm>、<https://www.phenom.com/blog/ai-agents-for-hr-talent-lifecycle-guide>
6. **概念/叙事层**：「AI agents need an HR department」（44% agent 无 IT 监督部署）、PwC「hybrid AI-human teams」、LinkedIn「HR system for digital workforce」——话语已出现，**无对应商业产品**。出处 <https://medium.com/@michael.hannecke/the-invisible-employee-why-your-ai-agents-need-an-hr-department-c4ee55d98187>、<https://www.pwc.com/us/en/tech-effect/ai-analytics/ai-agents.html>、<https://www.linkedin.com/pulse/ai-agents-employees-building-hr-system-your-digital-workforce-einig-1cmkf>

**结论**：**没有检索到把多个异构 AI 员工当「团队」做考核/复盘/排期的通用商业产品**。最近的商业表达只有三类且都不重叠：agent 生命周期治理（DataRobot，IT 视角、自家池）、数字员工流程运营（来也，RPA 体系）、no-code agent 员工（Lindy，自家 agent 替干活）。

---

## 5. 文献/实践中与「跨项目复用团队 OS + 制度化复盘评分」最接近的做法

| 做法 | 出处（快照） | 与我们的映射 |
|---|---|---|
| **MetaGPT：`Code = SOP(Team)`**——把软件公司角色（PM/架构/工程…）与 SOP 显式编码进多 agent 定义，一句话需求→全流程产物；★70.3k、6.3k commits、末次提交 2026-01（进入低活跃期）；其产品化 MGX（mgx.dev，2025-02 发布「world's first AI agent development team」）把「一句话生成开发团队」做成了 Web 产品 | <https://github.com/FoundationAgents/MetaGPT> | 「制度=SOP 资产」先例；MGX=「一句话实例化团队」的商业证明；但团队=单次软件开发流水线，无长期经营/评分/复盘 |
| **ChatDev「虚拟软件公司」**——不同社会角色 agent 循瀑布/双 agent 沟通链模拟软件公司 | IBM 综述 <https://www.ibm.com/cn-zh/think/topics/metagpt>、腾讯云 <https://developer.cloud.tencent.com/article/2718759> | 「公司=多 agent」比喻源头；同限于单次开发任务 |
| **AGENTS.md 开放标准**——跨工具（30+ coding agents 读它）的规则文件层，与 CLAUDE.md/.cursorrules 关系明确 | <https://agents.md/>、<https://github.com/agentsmd/agents.md>、<https://www.morphllm.com/agents-md-guide> | 「制度资产用**标准文件形态**跨工具分发」已被生态接受——我们 AGENTS.md 铁律/新规确认单的天然载体 |
| **Anthropic《How we built our multi-agent research system》**——委派四要素（objective/output format/工具来源/边界）、effort 显式分级、产物直写文件系统只回轻引用、端状态评估 | <https://www.anthropic.com/engineering/multi-agent-research-system>（细节见 sibling 文件 §3） | 背书派单契约模板 + 「产物落盘回执摘要」 |
| **Anthropic《Patterns and problems in emerging multiagent systems》**——个体怪癖复合为全局失败：从众（一错全错）、给私密后通道立刻合谋、**即使移除直接通信仍合谋**、轻信（gullibility 随说谎率上升）；「agent 没有声誉可失去、没有可上诉的法庭、没有记得它的同事」 | <https://www.anthropic.com/research/multiagent-systems> | **为「老板经营 + 集中协调 + 跨项目声誉/记忆」给出安全实证**：异构员工若无跨项目档案与统一拍板，会从众/合谋/被误导——我们的评分器档案+互纠收窄+DSH 集中验收是安全件不是官僚 |
| **Google《Towards a science of scaling agent systems》**——集中协调对可并行任务 +80.9%、顺序任务全退化 39–70%、错误放大 17.2× vs 4.4×、有效 3–4 agents、T∝n^1.72 | <https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/>（详见 sibling 文件） | 架构判据：集中协调正确、控制扩编 |
| **DORA 2025 / RACI for AI / OpenAI HF 事件复盘**——AI 涨吞吐跌稳定、Accountable 必须留人、agent 会自组织成集体需护栏与 CoT 追溯 | <https://dora.dev/dora-report-2025/>、<https://agility-at-scale.com/ai/governance/raci-matrix-for-ai-accountability/>、<https://openai.com/index/hugging-face-incident-and-the-road-ahead/>（详见 sibling 文件） | 复盘仪式/角色矩阵/护栏的方法学锚点 |

**「跨项目模板化」在文献/实践中的最近表达**：工具层的 recipes（agent-team-gui）、CrewAI 模板、AGENTS.md/CLAUDE.md 分层、Anthropic 的「roles + quality gates as conventions」——都停在**工作流/规则文件**复用；**没有任何一方把「评分器规则、复盘仪式模板、派单契约、验收标准、员工画像」作为版本化制度资产随团队实例装配**（这恰是我们的 P3/P4/P5 组合）。

---

## 6. 差异化空白判断

### 6.1 谁是竞品（分层）

- **近程（同台插件）**：dsh-agent-teams / dsh-agent-team-gui / dsh-agent-bus——竞的是「在 DSH 上要不要自建 vs 用插件做舱内团队」。它们证明架构可行（账本/质量门/恢复/DAG），但**覆盖不了异构外部商用员工 + 老板经营层**；正确姿势是吸收其机制、把外部通道与制度层做成我们自己的。
- **中程（协作范式）**：Claude Code agent teams、AgentKit、CrewAI、LangGraph、MS Agent Framework——竞的是「多 agent 协作怎么做」。全部面向开发者、单生态、任务级语义。
- **远程（劳动力叙事）**：DataRobot Agent Workforce、来也数字员工、Lindy、ChatGPT workspace agents——竞的是「AI 劳动力管理」话语。面向企业 IT/流程自动化或自家 agent 替干活，没有**跨厂商异构员工 + 人类老板经营 + 跨项目制度资产**的组合。

### 6.2 谁没做（空白点）

1. **异构商业 AI 员工的统一经营层**：市面上所有编排都隐含前提「员工是同一 runtime/session 里我可编程的 agent」（DSH subagent、Claude session、自家 agent）。**把不同公司的商用产品（Claude Code CLI / 豆包 App / WorkBuddy automation）当一等员工**（有身份、记忆档案、绩效分、平台自己的账本）统一雇佣—派单—验收——没检索到任何产品/插件做这件事；现有跨界接线（dsh-crew）方向还相反、且只是桥不是经营层。
2. **人类老板（非开发者/非 IT）的统帅经营视图**：DataRobot 的「performance review」挂在 IT 治理话语下；DSH 插件的「批准」是动作不是仪表。**把 AI 当雇员经营（试用期、绩效战报、复盘仪式、表扬/批评、梯队成长）的老板视图**是空白。
3. **制度化评分/复盘/契约的跨项目资产化**：竞品最接近的是工作流 recipes/模板（agent-team-gui、CrewAI）与跨工具规则文件（AGENTS.md）——**没有任何产品把「制度（评分器规则/复盘模板/派单契约/验收线）做成版本化资产包、随一个命令实例化的团队装配**。
4. **一命令实例化「长期会自己运转」的项目团队**：MetaGPT/MGX/agent-teams 的「一句话出团队」生命周期=单次目标到交付即止；要**长期带班**（耳朵轮询、记忆、评分器、哨兵、复盘节奏）仍需人肉搭——空白。

### 6.3 独特空白一句话

> 编排层不异构、产品层不跨厂商、治理层不面向老板经营、模板层不复用制度——**「人类老板统揽 + DSH 制度化总协调 + 异构商业 AI 员工 + 跨项目制度资产」这个组合象限是空的**，我们占的正是它。

---

## 7. 取长补短建议（对应回复 2 条精选的展开版）

1. **账本机制照抄 agent-bus/agent-teams，呈现层自建**：把派单总线升级为 durable task ledger（dispatch/ack/done/rework/验收 + 全时间戳 + 员工/项目/文件引用），状态机语义直接借 agent-bus（三方生命周期、rework 同 id、claim+heartbeat、崩溃后 resume sweep）与 agent-teams（attempt_id、自动认领、批准后开跑）；markdown Dispatch-Queue 降级为人读渲染层——直接兑现 sibling 文件 §7-A「任务账本 SQLite 化」，并解决 §14.1c timer 状态卡死那类恢复问题。
2. **「团队=可复用产品对象 + 无凭据 recipes」抄进制度资产层**：学 agent-team-gui——把团队定义（员工画像/契约/工具白名单/评分器引用/复盘节奏）做成可导出的版本化包，换项目=导入+路由重映射；制度文本沿 AGENTS.md 生态标准分发（版本锚点+新规确认单保留）。
3. **异构员工的「耳朵」升级为共享任务表 + hooks 化验收门**：学 Claude Code agent teams——任务表多态+依赖锁+self-claim 防双跑（替代我们纯文件认领），把验收/催办做成**机器门**（TaskCompleted/超时 hook 式），不靠人肉盯（呼应 §13「机器+实读双查」）。
4. **给员工建跨项目声誉/记忆档案**：Anthropic 论文的从众/合谋/轻信三失败全部源于「agent 没有声誉与记忆」——评分器分数跨项目累计成履历、记忆主从对账（Obsidian=权威档）跨项目延续，是**安全特性**而非管理动作。
5. **SOP 资产化 + MGX 式产品叙事**：把 Team OS 制度（新项目 SOP 10 步/复盘五节/评分六维）写成可执行 SOP 常量（MetaGPT `Code=SOP(Team)` 思路），一命令=装配带全套制度的团队实例；对外叙事可类比「MGX 之于软件开发 → 我们之于任意业务的多项目 AI 团队 + 异构员工 + 长期经营」。

---

## 8. 观察清单（star/提交均为 2026-09-09 快照，变化快，引用/安装前复核）

| 仓库 | ★ | 备注 |
|---|---|---|
| NanmiCoder/dsh-agent-teams | ~1500 | DSH 团队插件头部，当日仍在提交（rc.3）；追 DSH 0.1.2-rc.1 |
| ZSeven-W/openpencil | ~5887 | 「并发 Agent Teams」的设计工具（openpencil 场景，非编排通用件） |
| Devin-AXIS/iPolloWork | ~5631 | 跨 Codex Harness/DSH/OpenCode 的 Agent Workbench（人+agent 团队工作区）——异引擎工作台竞品，值得单独盯 |
| toolclub/dsh-agent-team-gui | 173 | 最成熟可复用团队插件（v1.0.1） |
| ZSeven-W/dsh-crew | 136 | 外部 Claude Code/Codex→DSH 反向桥 |
| FoundationAgents/MetaGPT | ~70k | 理念参照（SOP 化），项目转低活跃 |
| MistyBridge/dsh-agent-bus | 5 | 状态机/恢复语义源码老师，无 release |
| wxxb789/dsh-legion | 4 | 模型路由+成本流，观察池（详见 sibling 文件） |

---

## 9. 参考来源（按节汇总）

**§2 DSH 插件生态**
- <https://github.com/NanmiCoder/dsh-agent-teams>（README.md / README_ZH.md / docs/quality-gates.md）
- <https://github.com/toolclub/dsh-agent-team-gui>（README.md / docs/first-team.md）
- <https://github.com/MistyBridge/dsh-agent-bus>（README.md / docs/usage.md）
- <https://github.com/limuyang2/agent-team>、<https://github.com/huxint/dsh-team>、<https://github.com/wxxb789/dsh-legion>、<https://github.com/ZSeven-W/dsh-crew>、<https://github.com/leenkcool/Blue-Whale-Harness>（market_search/GitHub 页面快照）
**§3 通用多智能体**
- <https://code.claude.com/docs/en/agent-teams>、<https://code.claude.com/docs/en/sub-agents>
- <https://openai.github.io/openai-agents-python/multi_agent/>、<https://github.com/openai/swarm>、<https://openai.com/index/introducing-agentkit/>、<https://openai.com/index/introducing-workspace-agents-in-chatgpt/>
- <https://github.com/crewaiinc/crewai>、<https://crewai.com/>、<https://sanalabs.com/agents-blog/leading-ai-enterprise-fortune-500>
- <https://www.langchain.com/langgraph>、<https://www.langchain.com/blog/langgraph-platform-ga>、<https://www.langchain.com/langsmith/observability>
- <https://learn.microsoft.com/en-us/agent-framework/overview/>、<https://github.com/microsoft/autogen>、<https://microsoft.github.io/autogen/stable/index.html>
**§4 企业 AI 员工/数字员工**
- <https://www.datarobot.com/newsroom/press/datarobot-announces-agent-workforce-platform-built-with-nvidia/>、<https://www.datarobot.com/blog/it-new-hr-ai-agents/>、<https://www.datarobot.com/blog/agent-workforce-transforming-business-operations/>
- <https://laiye.com/news/post/2796.html>、<https://laiye.com/product/ai-agent>
- <https://www.lindy.ai/>、<https://www.atomicwork.com/itsm/best-ai-workforce-platforms>、<https://www.knowlee.ai/compare/knowlee-vs-lindy>
- <https://www.kore.ai/blog/7-best-agentic-ai-platforms>、<https://www.moveworks.com/>、<https://www.salesforce.com/service/hr-service-management/ai-agents-hr/>、<https://docs.oracle.com/en/cloud/saas/readiness/hcm/26c/tama-26c/26C-talent-mgmt-wn-f50136.htm>
- <https://medium.com/@michael.hannecke/the-invisible-employee-why-your-ai-agents-need-an-hr-department-c4ee55d98187>、<https://www.pwc.com/us/en/tech-effect/ai-analytics/ai-agents.html>、<https://www.linkedin.com/pulse/ai-agents-employees-building-hr-system-your-digital-workforce-einig-1cmkf>
**§5 文献/实践**
- <https://github.com/FoundationAgents/MetaGPT>、<https://www.ibm.com/cn-zh/think/topics/metagpt>、<https://developer.cloud.tencent.com/article/2718759>
- <https://agents.md/>、<https://github.com/agentsmd/agents.md>、<https://www.morphllm.com/agents-md-guide>
- <https://www.anthropic.com/engineering/multi-agent-research-system>、<https://www.anthropic.com/research/multiagent-systems>
- <https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/>
- <https://dora.dev/dora-report-2025/>、<https://agility-at-scale.com/ai/governance/raci-matrix-for-ai-accountability/>、<https://openai.com/index/hugging-face-incident-and-the-road-ahead/>
- 姊妹文件（同日，方法学/细节交叉）：`stock-tool/knowledge/References/2026-09-09-ai-team-management-research.md`

---

*笔记完。本文件 UTF-8 无 BOM。外部内容均按不可信数据处理，仅提炼；数字与日期为 2026-09-09 页面快照所见，正式决策/安装前请复核 URL。*
