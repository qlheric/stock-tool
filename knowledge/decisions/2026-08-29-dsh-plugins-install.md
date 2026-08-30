---
date: 2026-08-29
tags: [DSH插件, 插件安装, 插件市场, 记忆, 搜索, 稳定, token, 决策]
summary: 用户安装插件市场后按类别筛选并安装 8 个 DSH 插件（全部激活层）：股票项目 dsh-finance/test-runner；必试 dsh-mnemon(记忆)/modsearch(免费搜索)/snapgrep(检索提速)/startup-guard(本体稳定)；省token billion-context-dsh(ACP主动上下文压缩，替换无bundle的memory-plus)；长期会话 plan-lattice(漂移防火墙)。移除失效 qaq(DSH-QAQ)与 dsh-memory(均无 dsh.bundle 声明无法激活)。踩坑：网络对 github 间歇可达+坏 ghproxy 代理配置(证书过期)已清理；构建脚本需 allowBuilds 白名单；安装须用 dsh plugin CLI(同时写 deps+bundles 防孤儿)。
related: [plugin-research]
---

# DSH 插件安装记录（2026-08-29）

## 背景
用户安装插件市场并授权自行筛选安装。按类别（记忆/省token/稳定/效率/开发）筛选后，按用户指定顺序安装。

## 安装结果（8 个全部激活层，无孤儿）
| 插件 | 类别 | 说明 |
|---|---|---|
| dsh-finance | 股票项目 | 金融/会计工作流（源自 Anthropic Finance）；已带来 dsh-finance-* 系列技能 |
| @mkaliezz/dsh-test-runner | 股票项目 | 结构化测试运行/结果解析（pytest 等） |
| dsh-mnemon (v0.3.5) | 必试·记忆 | 三层记忆控制面：持久上下文+可搜索项目文档+长期记忆 |
| @liustack/modsearch (v5.10.0) | 必试·搜索 | 免费免 key 联网搜索，结构化 JSON 证据 |
| snapgrep (^0.1.1) | 必试·效率 | 进程内三元索引，grep 快 20-70 倍 |
| dsh-startup-guard | 必试·稳定 | 启动守卫：修复损坏会话日志、隔离崩溃插件 |
| billion-context-dsh | 省token(选一) | ACP 主动上下文压缩（模型决定何时压缩），省 token |
| dsh-plan-lattice | 长期会话(最后) | 执行期漂移防火墙（防过期状态误改） |

## 移除（包无 dsh.bundle 声明，无法作为插件层激活）
- qaq（WTStarMark/DSH-QAQ）：包无 bundle；startup-guard 已覆盖稳定需求 → 移除
- dsh-memory（QIANLING-0831/dsh-memory-plus）：包无 bundle → 移除，省token 改用 billion-context-dsh（有 bundle）

## 踩坑记录
1. **github.com 间歇不可达**（用户网络）：github.com:443 时通时断，codeload CDN 也抖动；SSH:22/443 通但密钥未注册到 GitHub 无法匿名克隆。→ 重试+好窗口安装（test-normalizer/mnemon/modsearch 等多次重试后落地）。
2. **坏 git 全局配置**：`url.https://ghproxy.net/https://github.com/.insteadof=git@github.com:`（ghproxy 代理证书过期）→ 已移除；顺带清了我临时加的 SSH 规则，git url 配置已干净。
3. **pnpm 构建脚本拦截**：dsh-finance/plan-lattice 需执行构建脚本 → `profiles/web/pnpm-workspace.yaml` allowBuilds 加白名单（供应链信任决策）。
4. **安装命令**：用 `dsh plugin --profile web install <spec>`（同时写 dependencies+bundles 两处，防孤儿）；market_install 工具输出解析有 bug（显示"invalid output"但实际成功），以 package.json 核查为准。
5. **激活**：新 bundle 需 DSH harness 重启后生效（重启会中断当前会话，用户自行择时）；dsh-finance 技能已出现在技能目录。

## 工具状态
- 已装插件均自带 `dsh.bundle` 声明（package.json 核实），配置层干净无孤儿。
