---
date: 2026-08-29
tags: [发令者, 工作流, 子代理, claude code, 学习闭环, 操作手册]
summary: 发令者工作手册：盘点本机全部可调用工作流（DSH 子代理/workflow/ralph、claude code CLI、DSH 技能、Guide Dog、搜索工具），写明各自的适用场景与调用方式，以及"发令者姿态"操作约定与学习闭环机制（周末=学习窗口，投资理论→进化策略）。
related: [memory-design, evolution-philosophy]
---

# 发令者工作手册（2026-08-29 建立，用户确认）

> 用户定调：**本 agent 是发令者**——该用本机已有工作流就直接用，该调 claude 就调，无需逐个征求用户确认；
> 用户负责定方向与拍板，执行细节由 agent 主动推进。用户说"我与你同在"。

## 一、可调用工作流清单（本机实测可用）

### 1. DSH 本机工具（首选，零额外成本）
| 工具 | 适用场景 | 用法 |
|---|---|---|
| `subagent`（后台子代理） | 独立调研/审计/专项实现，不占用主会话上下文 | 后台启动并行多个；完成后结果回传 |
| `workflow` | 大规模多代理编排（多文件审计/多角度交叉验证） | 用户明确要求大规模编排时用 |
| `ralph` | 用户明确要求 fresh-agent 迭代时 | 不主动用 |
| goal 工具 | 长线目标跨轮自动续跑 | 大目标先建 goal |
| Guide Dog（MiniMax） | 视觉检查/图像视频音乐生成/TTS/联网搜索 | 图表与页面截图 QA 必用 `guide_dog_inspect` |
| web_search / x_search / read_page | 联网调研 | 学理论、查行情资讯、查库 |

### 2. claude code CLI（本机已装，2.1.241，PATH 可用）
- 命令：`claude -p "提示词"`（headless 单发）/ `claude`（交互）
- 本地配置：`C:\Users\<user>\.claude\CLAUDE.md`（中文输出、称用户"老大"、uv 包管理、deepseek-v4-pro、改文件前确认、agent 自动模式）
- claude 自带技能：frontend-design（前端设计）、pdf（读PDF）、webapp-testing（页面测试）、skill-creator、app、coze-chat、hallmark、web-artifacts-builder
- **适用**：前端设计稿/UI 实现、PDF 研报精读、需要 claude 系技能栈的任务
- ⚠️ claude 按自身 CLAUDE.md 规则改文件前会向用户确认；发令者用它时把任务边界写清楚（哪些文件可改）

### 3. DSH 技能（会话内直接加载）
- stock-tool（本项目运维手册，涉及本项目必读）
- stock-tool-recovery（断网/数据缺失恢复）
- dsh-finance 系列：journal-entry / reconciliation / statements / variance / close / audit / sox / research / portfolio-risk
- stock-tool 后端脚本：scripts/ 下 migrate_*/make_test_db/full_audit_db 等

### 4. stock-tool 项目内工作流
- 服务部署：删 logs/scheduler_alive.txt → watchdog 60 秒内自动重启（D7 自愈通道，注意 30 分钟冷却：重启前先查 watchdog_stall_restart.txt 时间）
- 测试：make_test_db_20260829.py 制隔离库 → DATABASE_URL 指向测试库跑 pytest（绝不碰生产库）
- 数据修复：见 stock-tool-recovery 技能
- **Obsidian 多 AI 协作体系（派单/收单/验收/操作规则）**：加载 `obsidian-collab` 技能（2026-08-31 固化；含 Vault 结构/四 AI 角色矩阵/派单格式/验收流程/镜像同步/历史范例），不用再让用户提供文件地址。
- **夜间值守哨兵（night_watch.py）使用规矩（用户 2026-08-30 定）**：白天用户在场**不跑**；用户说"我去休息/睡了"之类 → 启动哨兵（后台 job，每 10 分钟查 health，连续 3 次失败微信告警）；用户回来/说不需要 → 停掉（job_kill + 确认无 python 残留进程）。日志 logs/night_watch.log。
- **git 版本控制（2026-08-29 建立，仓库根=stock-tool/）**：
  - 铁律：**每批改动前先 git status 确认干净 → 改完测试通过 → commit（信息写清改了什么+验证结果）→ 再部署**；重大里程碑打 tag（如 v0.2.0-beta2-20260829）
  - 提交信息格式：`<type>: <简述>`（feat/fix/refactor/docs/chore），正文写验证结果（如"342 测试全过"）
  - 回滚：代码改坏 → `git checkout -- <文件>` 或 `git revert <commit>`；想回看历史 → `git log --oneline` / `git diff <commit>`；整个目录回退 → `git reset --hard <commit>`
  - 排除规则见 .gitignore（data/backups/logs/venv/node_modules/dist/.env 不入库）；**数据库回滚靠每日 03:30 的 db 备份，代码回滚靠 git，两者合起来=完整恢复**

## 二、发令者操作约定（用户 2026-08-26 确认 + 8-29 强化）
1. 主动发起：遇到新问题/新功能先调研再实现，不等待指令。
2. 本机工具直接用：子代理/claude/Guide Dog/搜索，哪个合适用哪个。
3. 需要外部资源（GitHub 库/因子库/理论资料）自行获取。
4. **学习闭环**：持续学习投资理财炒股理论 → 沉淀 knowledge/decisions → 映射到进化策略（因子/条件/维度/仓位）→ 全量回归后上线。周末（非交易日）= 最佳学习窗口。
5. **改前留痕**：任何改动前保证 git 基线干净，出问题随时 `git diff` 看清改动、`git checkout` 秒级复原。

## 三、学习闭环机制（2026-08-29 启动）
- **输入**：web_search/x_search 研报与论文、A股情绪周期/游资生态资料、行为金融经典理论（凯利公式/处置效应/动量因子等）
- **沉淀**：每主题一篇 `knowledge/decisions/YYYY-MM-DD-<topic>.md`（frontmatter + 理论→依据→项目映射→可落地清单），更新 INDEX.md
- **落地**：可量化因子/条件 → factor_service/TAIL_FACTOR_GROUPS/morning FACTOR_GROUPS 候选；仓位/止损理论 → 择时闸门/风控模块候选；全部走"全量测试→部署"闭环
- **节奏**：周末主学；交易日以运维与进化验证为主；用户"我与你同在"= 可随时把学习成果讲给他听
