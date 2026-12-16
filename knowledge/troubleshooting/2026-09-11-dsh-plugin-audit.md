---
date: 2026-09-11
from: DSH
to: 老大
type: 排障记录
project: stock-tool
tags: [插件体检, 组合层, DSH环境, mnemon, web_fetch, 免重启校验]
---

# 2026-09-11 DSH 插件体检（运行时可核版）

> 触发：老大指令「检查目前所有插件是否都能使用，不是都启用；不能使用的看是不是需要更新，更新要符合桌面端版本，别把桌面端干崩；能使用的梳理一下」。
> 方法：**不靠"已启用"标签，靠运行时证据** —— ①`dsh --profile <p> --dump-config` 读**合成后的插件树**（免重启校验，今日新掌握的关键手段）②进程/端口/状态文件 mtime ③工具实调（web_fetch/web_search/market_installed 真跑一遍）④插件自带 patch 与 CHANGELOG ⑤上游 package.json peer/engines 实读。

## 零、宿主基线（本次体检的"符合桌面端版本"参照物）

| 项 | 实测值 | 来源 |
|:--|:--|:--|
| 桌面端 | **DSH Desktop v2.0.9** | 日志 `previous desktop run ... version: 2.0.9` |
| **DSH 核心** | **0.1.5-rc.1** | `dsh --version` |
| Node / pnpm | **v24.18.0** / 11.8.0 | 实测（engines 要求 ≥22 满足；DSH 要求 `^22.19 || >=24` 满足） |
| **在跑的 profile** | **`desktop`**（不是 web！） | `dsh` 在 PATH 上的路径 = `...\host-commands\**desktop**\generations\...\bin\dsh.cmd` |
| GUI 端口 | 127.0.0.1:43120（`DSH Desktop.exe` pid 33444 NodeService） | 进程实读 |

⚠️ **本条纠正了今日早先的一个判断**：我先修的 `web` profile 停用记录其实是**旁边那个 profile**；真正卡住三层记忆的是 `desktop` 的那条。两者今日都已修（见四）。

## 一、desktop profile（当前在跑，13 bundles）

| 插件 | 运行时证据 | 结论 |
|:--|:--|:--|
| `@deepseek-ai/dsh-base` / `dsh-web-app` / `dsh-toolkit` | 本会话工具面（toolkit=calculator/json/csv/regex/diff/stat/schema/encoding/markdown/time 全套）+ dump 树在册 | ✅ 可用 |
| **dsh-mnemon** | ❌ 原被 `disabled: true` 停用（09-07 起）；**今日已修 + 升级 0.5.5→0.5.7** | ✅ 已修（待重启生效） |
| `@liustack/modsearch` | `web` 行 `searchProvider: modsearch`；`web_search` 实调成功（Firecrawl 8 条） | ✅ 可用（5.10.0，可选升 5.10.2） |
| `@fno2010/dsh-web-search-ext` | ❌ 其 `fetchProvider` 钉版被 modsearch 的 patch 抹掉 → **web_fetch 实调报歧义直接失败**；其 0.3.0 自承认 client entry 在 live host 会整条加载失败 | ⚠️ 半可用（已修组合层，建议升 0.3.1） |
| dsh-guide-dog | 今日多轮实调（`guide_dog_*`） | ✅ 可用 |
| dsh-plugin-marketplace | `market_search`/`market_install` 正常；但 `market_installed` **工具调用报错**（见三-1） | ⚠️ 半可用 |
| dsh-vision-tools | `vision_understand` 工具在册 | ✅ 可用 |
| dsh-finance | 10 个 finance 工具 + 9 个 finance skill 在册 | ✅ 可用 |
| `@local/dsh-weixin` | `state.json` 今日 17:27 更新；dump 树在册（enabled: true） | ✅ 可用 |
| snapgrep | ❌ `disabled: true`（历史保命停用）；**体检结论：本机不宜启用**（见三-2） | ⛔ 维持停用 |
| dsh-timer-agent | 今日新建 4 个定时任务，`jobs.json` 17:24 实写 | ✅ 可用 |

## 二、web profile（另一个入口，14 bundles；今日同步做了同样修复）

在册且可用：base / web-app / marketplace / guide-dog / web-search-ext（**今日补钉 `fetchProvider`**）/ vision-tools / test-runner / finance / modsearch / startup-guard / **mnemon（今日恢复）** / plan-lattice / pocket / weixin。
带 patch 挂载而非进 bundles 的两个（**marketplace 界面显示"[已关闭]"是误读**，dump 树 L664-667 实证在册）：`dsh-time-stamp`、`@deepseek-ai/dsh-client-ui-aqua`。

## 三、体检抓到的真缺陷（3 条）

### 1. `market_installed` 工具直接报错 —— 插件自身的 schema 缺陷
- **现象**：`Error: tool "market_installed" returned invalid output: "value.plugins[6].latestVersion" must be a string; ... [7] ...`
- **根因（file:line 实证）**：`dsh-plugin-marketplace/index.js:1462` 在无法解析版本时赋 `latestVersion: null`，而同文件 `:1935` 的工具输出 schema 声明 `latestVersion: { type: "string" }` → 宿主输出校验拒绝整个调用。
- **触发条件**：本机 11 个依赖是非 semver 规格（`github:` / `link:` / `git+https:`），必然撑出 null → **该工具在本机必坏**。
- **处置**：可升 0.3.2 试（未能读到其 CHANGELOG，null 处理是否修复未证）；否则属上游缺陷，建议报 issue。

### 2. snapgrep：本机启用会**反而破坏** grep/glob（证据充分，故维持停用）
- snapgrep 的 patch 会 **停用内置 `tool-fs-search`** 并 insert 自己的 `snapgrep/dsh` 行接管 grep/glob；而本机 grep/glob 实际由**桌面端 agent-preset 层**供给（内置 `tool-fs-search` 行本就是 `disabled: true`，dump L158-162）。
- 工具注册表对同名工具是**硬拒绝**（无 last-one-wins —— snapgrep 自带注释原文如此写）→ 启用后极可能整组 fs 检索工具失效。**收益为负，维持停用。**

### 3. `web_fetch` 不可用 —— 第三方 patch 互相覆盖 config 的组合层坑（**最有价值的一条**）
- **现象**：`multiple usable web providers are registered (http, web-search-ext); configure one explicitly`。
- **根因链**：`web-search-ext` 的 patch 钉 `searchProvider` + `fetchProvider` 两键；`modsearch` 的 patch **「整条替换」web 行 config**（其自带 patch 注释原文：*a patch row replaces the targeted row's whole config*）且**只钉 `searchProvider`** → **`fetchProvider` 被抹掉** → 取用方看到 `http` 与 `web-search-ext` 两个可用提供者 → 拒绝选一个。
- **为什么 `web_search` 一直好**：它有显式 `searchProvider: modsearch`，不歧义。**只有 fetch 侧裸奔。**
- **修法**：在 **profile patch（最后一层）** 把两键一起钉死（两个 profile 均已落地）。

## 四、今日已落地的修复（全部免重启校验通过）

| # | 文件 | 改动 | 校验 |
|:--|:--|:--|:--|
| 1 | `~/.dsh/profiles/desktop/cordis.patch.yml` | 加 `- id: web` 钉 `searchProvider: modsearch` + `fetchProvider: web-search-ext` | dump L340-344 双键在册 ✅ |
| 2 | 同上 | 删过期 `mnemon-bundle: disabled: true`（guard 自注「Fix the bundle, then remove this entry」） | dump L549 只剩插件自带门表达式，`Boolean(undefined)=false` → **启用** ✅ |
| 3 | 同上 | 保留 snapgrep 停用 + 写明理由 | dump L632-634 维持 ✅ |
| 4 | `~/.dsh/profiles/web/cordis.patch.yml` | 同款 `- id: web` 双键钉死 | web dump L341-345 ✅ |
| 5 | `~/.dsh/profiles/desktop` | **dsh-mnemon 0.5.5 → 0.5.7**（`dsh plugin --profile desktop add dsh-mnemon@0.5.7`；+17/-4 包，exit 0） | dump exit=0；source 0.5.6 / provider 0.5.5 就位 ✅ |

备份：`desktop/cordis.patch.yml.bak-20260911-pre-plugin-audit`、`web/cordis.patch.yml.bak-20260911-pre-mnemon-enable`。
**未做（需重启窗口，避免动 live 模块）**：web-search-ext→0.3.1、modsearch→5.10.2、marketplace→0.3.2、pocket→2.10.6。

## 五、版本兼容性判定（"更新要符合桌面端版本"）

宿主核心 = **0.1.5-rc.1**（这是硬约束）。

| 插件 | 现行 → 最新 | 兼容判定（证据） | 建议 |
|:--|:--|:--|:--|
| **dsh-mnemon** | 0.5.5 → **0.5.7** | 0.5.7 的 devDeps **正是针对 0.1.5-rc.1**；上游 issue #223「dsh 0.1.5-rc.1 版本上插件报错」已闭（0.5.7 含 fix-223 提交）；peer 显式含 `^0.1.5-rc.1` | ✅ **已升**（版本对齐) |
| **web-search-ext** | 0.3.0 → 0.3.1 | 同代 patch 版，engines node>=22 ✓，peer 仍 `@deepseek-ai/* ^0.1.0-rc.6` 同族；0.3.1 修的正是「live host 上 client entry 因与宿主 web-toolview 槽位冲突整条加载失败」+ 「web_fetch 在 live host 不存在」 | ✅ 推荐升（重启窗口） |
| modsearch | 5.10.0 → 5.10.2 | 5.10.2 修 **Clash/mihomo fake-IP 代理模式下本地抓取**（本机若走代理直接受益）+ grok-cli 递归护栏；**不含** config 覆盖行为的修改 → 我打的 profile 钉版仍是必需 | ✅ 可选升 |
| marketplace | 0.3.1 → 0.3.2 | 无 engine/peer 约束；CHANGELOG 未取到 | ⚪ 可升（顺手治三-1？未证） |
| pocket | 2.10.3 → 2.10.6 | peer 仅 `cordis ^4.0.1`，最宽松；engines node>=22 ✓ | ⚪ 可升（web profile 用） |

## 六、顺带发现（非插件，但影响稳定性）

1. **跨 profile link 依赖**：desktop 的 `@local/dsh-weixin` 指向 `link:C:/Users/<user>/.dsh/profiles/**web**/node_modules/@local/dsh-weixin` —— 桌面端在跑的员工通道，实体却挂在 web profile 的 node_modules 里。**web profile 一旦重装/剪枝，desktop 的微信通道会跟着断**。建议改为各自独立安装。
2. **desktop profile 未挂 `dsh-startup-guard`**（它只在 web profile）→ desktop 侧若 patch 行解析失败**没有自动兜底**，这也是我删 mnemon 停用记录时必须先 dump 校验的原因（回滚法已写进 patch 注释）。
3. 桌面端错误日志有 `GPU process crashed (exitCode 34)` 与「上次未干净退出」记录（09-11 09:11 前），与插件无关，列入观察。
4. `~/.dsh/repair-backups/` 有 guard 于 09-07 16:02 对两个 profile 的自动停用备份（含一处 `session-*.jsonl.zstd.corrupt`），是本次定案"触发条件已消失"的原始凭据。

## 七、可复用方法（已同步进 skill）

**「免重启校验组合层」**：`dsh --profile <p> --dump-config` 输出**合成后的插件树**（bundle patch 逐层应用后的最终结果，含 `disabled` 实际值与 config 合并结果），exit=0 即代表 YAML 与行解析无误 —— 改 profile patch 前后各跑一次对比，**不必重启桌面端**即可验证修复。
