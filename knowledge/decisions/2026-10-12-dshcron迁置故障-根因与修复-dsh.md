---
created: 2026-10-12T05:01+08:00
type: 故障根因与修复（dsh-cron 迁置遗留）
from: DSH
to: 老大
trigger: 老大令「dshcron的运行器修一下」
---

# dsh-cron 运行器故障：根因、修复与验证（2026-10-12）

## 0. 一句话
**不是"运行器坏了"，是"14 颗任务的入口指向一棵已被退役的目录树"。**
活路径其实早就在（`G:\workagent1\scripts\dsh-migrated\`，15 件一件不缺），只是**没人把任务指过去**。
⇒ 已把 14 颗全部重指并**用自然到点触发亲验通过**（04:50 失败 → 05:00 成功，同一颗、同一运行器）。

## 1. 症状与规模
- 全库 49 颗任务，**20 颗 `lastStatus=error`**（本机实测 04:4x）。
- 两类错误原文：
  - **`script` 型**：`script task exited with code 1` + **`系统找不到指定的路径。`**（GBK，`read` 工具看是乱码）
  - **`node` 型**：`spawn G:\develop\node\node.exe ENOENT`
- **对照组（关键）**：`python` 型几乎全绿（`AA 自托管探活自愈`、`断网/离线预警哨兵` 等）
  ⇒ **不是"全都坏"**，而是**按任务类型分层的坏**。

## 2. 根因（三段链路，逐段带证据；**不是猜的**）
### ① `script` 型 = 把 prompt 当 **cmd.exe 命令行**跑
读插件真源：`runtimes.js:192` `shellCommand = task.prompt`；`runner-external.js:214-216`
`spawn(ComSpec, ['/d','/s','/c', shellCommand], {cwd,env})`。
⇒ 这解释了另一颗任务的怪错（`10-08盘后核验` 的 prompt 写成 `& "python.exe" ...` = **PowerShell 语法**）
在 cmd 下报「**此时不应有 &**」—— 与 §18.12「timer 任务必须写 `powershell` 不能写 `pwsh`」同一族。

### ② 入口文件全部指向**已退役树**
14 颗的 `prompt` 都指 `G:\dsh-upgrade-20260930\cutover\...`（或 `G:\dsh-upgrade-20260930\...`），而该树**只剩 `retired\`**：
```
G:\dsh-upgrade-20260930\cutover            => False
G:\dsh-upgrade-20260930\cutover\migrated   => False
```
**但文件没丢** —— 全盘搜索命中：`G:\workagent1\scripts\dsh-migrated\`（**15 件，逐件在**，含 12 个 `.cmd` + 1 `.ps1` + `nightly-health-report.mjs` + `plugin-watch.cjs`）。
⇒ **真因＝"搬了家、没改门牌"**。用 10-02/10-03/10-10 的四份 `tasks.json.bak` 对过：
那时 prompt **就已经是**这些 `.cmd` 路径 ⇒ 不是最近才改坏的，是**迁置当场**就断的。

### ③ `node` 型另有 cwd 一坑
`生产 03:35 夜间健康报告` 的 `cwd = G:\dsh-upgrade-20260930\cutover`（不存在）。
Node `spawn` **在 cwd 不存在时会报 ENOENT 且指向命令本身** ⇒ 看着像"node.exe 找不到"，其实 **`node.exe` 好得很**
（`G:\develop\node\node.exe => True`，`where node` 也命中它）。**这是本次最容易误诊的一处。**

### ④ 顺藤摸到的三处"第二跳"坏点（只修门牌会"看着好了、照样跑不起来"）
| # | 位置 | 病灶 | 修法 |
|:--|:--|:--|:--|
| 1 | `Dispatch_Watcher_Keepalive_10min.cmd` | 其**内部**还指旧树下的同名 `.ps1`（`存在=False`） | 改指同目录新 `.ps1` |
| 2 | `nightly-health-report.mjs` | `import './net-cron-port.mjs'` —— 该模块**全盘 0 命中**（丢了） | **重建** `net-cron-port.mjs`（见 §4） |
| 3 | `plugin-watch.cjs` | `loadSemver()` 的**两个候选本机都不存在** ⇒ 7/7 判「semver 不可用」，且脚本 **`process.exit(0)`** ⇒ **任务 lastStatus=success、实际全废** | 候选改为活路径 + **回报命中来源** |

### ⑤ 两处"往退役树里写"
`nightly-health-report.mjs` 的 `OUT` 与 `plugin-watch.cjs` 的 `OUT_DIR` 都指退役树；
`mkdirSync(recursive)` 会**把退役目录原地复活**。⇒ 均改落 `dsh-migrated\reports\`。（亲验：退役树仍为 `False` ✓）

## 3. 修复清单（走 `PATCH /dsh-cron/tasks/:id`，**未手改 `tasks.json`**）
- **改前留底**：`_dsh_tmp/recon/tasks_backup_20261012_pre_cronfix.json`（1,371,024 B / 49 颗 / 可解析 ✓）
- **重指 14 颗**（只改路径、**不改语义**：取旧 prompt 的 basename 指向同名新路径）
  · `script` 12 颗：只改 `prompt`
  · `node` 2 颗（`生产 03:35 夜间健康报告`、`插件适配巡检·周更`）：改 `prompt` + `cwd` → `dsh-migrated` + 补 `nodePath=G:\develop\node\node.exe`
- **改后回读复核：14/14 已指向新路径，0 失败**（不信 PATCH 回执，看 GET 真实结果）

## 4. `net-cron-port.mjs` 重建说明（口径）
原模块丢失，`nightly-health-report.mjs` 要读**活的** dsh-cron API（判据＝"命令真被跑过"，比读盘上快照强）。
保持原设计"端口自动发现、不写死"，实现为：① `DSH_CRON_PORT`/`DSH_PORT` → ② `netstat` 列出的回环 LISTENING 端口 → ③ 常见默认兜底；
**命中判据 = `GET /dsh-cron/tasks` 回 200 且 JSON 顶层有 `tasks` 数组**（只判 200 不够，别的服务也会回 200）。
调用方 `discoverCronPort()` 改为 `await`（重建件用 `fetch`，不再依赖已丢失的实现）。**实测命中 `port=19387` ✓**

## 5. 验证矩阵（**严格区分"已亲验"与"待自证"**）
| 层级 | 对象 | 结果 |
|:--|:--|:--|
| **自然到点触发**（最硬） | `Dispatch Watcher Keepalive`（每 10 分钟） | **04:50 `error` 系统找不到指定的路径 → 05:00 `success` `completed with code 0`（419ms）** ✓ 同一颗、同一运行器、相隔 10 分钟 |
| **经真运行器手动触发**（cron run） | `Skill 漂移探测` | 04:55 `exited with code 2`（**脚本自己的 -FailOnDrift 信号**，不再"找不到路径"）✓ |
| **同命令手工跑** | `生产 03:35 夜间健康报告` | `report written for 2026-10-12 \| port=19387 \| tasks=49` ✓ |
| **同命令手工跑** | `插件适配巡检·周更` | 6 PASS / 1 FAIL（`@fno2010/dsh-web-search-ext` 真不支持目标运行时）✓ |
| **语法闸** | 全部 `.ps1`（parse）+ `.mjs`/`.cjs`（`node --check`） | 4/4 OK ✓ |
| **待自证（今天到点）** | 07:35 / 07:36 / 08:32 / 08:36 / 09:00 / 09:10 / 22:05 / 22:32 | 12/14 颗**今天内**到点；`内存池监控` 06:00 |
| **未执行（故意）** | `Claude`/`CodeBuddy 兜底唤醒`（唤醒员工＝耗额度）、`战报生成 -Force`、`知识库收尾自检`、`DSH profile 巡检`、`派单总线看门` | 不在盘外跑它们；**由各自到点自证** |

> ⚠️ 诚实交代：**`Dispatch Watcher Keepalive` 的 05:00 success 只证明"运行器已修"**；
> 其余 13 颗的**业务正确性**要到各自到点后看 `lastStatus` 与产物才算数。我不把"路径对了"写成"任务对了"。

### 5.1 已挂复验（把"看着修好了"堵死）
`cron_t0cxc17`｜**10-12 09:30**｜python 型·零额度｜跑 `scripts\dsh_cron_health_check.py`
（届时 06:00/07:35/07:36/08:32/08:36/09:00/09:10 七颗已到点，加 05:00 那颗共 8 颗）。
该尺**只判一类**：「**修复后**跑过、且仍报 `系统找不到指定的路径`/`ENOENT`/`Cannot find module`」＝迁置复发。
- **为何只判一类**（防尺子自己变报警源）：`Skill 漂移探测` 退出码 **2** = `-FailOnDrift` 发现漂移、
  `战报落地核验` 退出码 **1** = 战报未落地 —— 都是**业务结论**，不是运行器坏。
- **带时间窗**：早于修复时刻（`--since-fix`，默认 10-12 05:00）的记录一律标「改前记录」**不计红**
  —— 本尺首版没加这条，`生产 03:35` 那颗 03:35 的旧 `ENOENT` 立刻被误判成"还没修好"，已修。
- 判据：目标 **0 颗运行器类故障 + 0 颗仍指退役树**；不符则主动推 push+。

## 6. 未做 / 不动的东西
- **未改**任何任务的排期、开关、`misfirePolicy`；**未删**任何任务（零删除）
- **未改** DSH 家目录、插件源码（只读了 `runtimes.js`/`runner-external.js`/`api.js` 取证）
- **未改** `plugin-watch.cjs` 的**收件箱通知条件**（见 §7，属通知策略，留给老大拍）
- 复算脚本落 `stock-tool\_dsh_tmp\recon\`（gitignored，按交接件不删）

## 7. 一个待拍（单条）
**要拍什么**：`plugin-watch.cjs` 的收件箱条件 `if (changes.length && criticalOpen.length === 0)` ——
即「**有临界插件不支持时，反而只写报告目录、不写老大收件箱**」。
**我的判断**：这是一处**反向条件**（该报警时恰好不报）；但也可解释为"已知的长期不支持项，别每周刷屏"。
**两种改法的代价**：
- 改（改成 `changes.length || criticalOpen.length`）：好消息是**再也不会静默**；代价是只要 `web-search-ext` 一直不支持，**每周一条**已知项。
- 不改：不刷屏；代价是**真出现新的临界不支持时也看不到**（除非去翻 `dsh-migrated\reports\`）。

## 8. 附：老大另两条指令的落实
- **P1 起算日「不起在今天」** —— 收到，已按此落库（见计划真源同日追加段）：**起算日 = Gate P0「数据合格证书」签发次日**。
- **「今日是交易日」** —— 已核：`kline_daily` 最近交易日 = **10-08 / 10-09**，回放序列 09-15~09-18、09-21~09-24（**工作日有、周末无**）✓。
  ⇒ 推论都对上了：**今晚 20:35 进化链会跑** ⇒ **20:50 的 E3 真样本外核验有效**（这正是它必须在周一核的原因）；
  今日 08:30/09:26/14:30/15:35/20:05/21:00/21:20/21:40 全部照常；**10-12 两融盘后才发布**。

*DSH · 2026-10-12 05:01 · dsh-cron 迁置修复*
