---
date: 2026-09-02
tags:
  - 插件安装
  - 市场安装
  - git镜像
  - SSH
  - HTTPS
  - gh-proxy
  - 踩坑
summary: 装插件市场三层坑：①市场 clone 走 SSH 无 key 报 publickey；②插件 source 是 HTTPS，只配 SSH
  重写不够；③ComposioHQ 非标准市场格式装不了。修复：git --add 配 SSH+HTTPS 两条镜像重写，换
  obra/superpowers-marketplace 标准市场，先装市场再装插件。
related:
  - plugin-install
---
# 插件市场安装踩坑：SSH/HTTPS 镜像重写 + 市场格式 + 装市场顺序

## 现象
1. `/plugin marketplace add ComposioHQ/awesome-claude-skills` 先报 `Permission denied (publickey)`（SSH clone 失败），修好镜像后又报 `Marketplace file not found`（仓库非标准市场格式）。
2. `/plugin install superpowers@superpowers-marketplace` 报 `Marketplace not found`（顺序反了，市场未注册）。

## 根因（三层）
1. **SSH 协议**：市场 clone 底层走 `git@github.com:`，国内无 SSH key → publickey。
2. **HTTPS 也要重写**：插件 source 是 `https://github.com/...`，只配 SSH 重写不够，HTTPS 直连仍被墙。
3. **市场格式**：ComposioHQ/awesome-claude-skills 根目录无 `.claude-plugin/marketplace.json`（藏在嵌套 `composio-skills/` 子目录），不是标准市场，装不了。

## 排查：GitHub 通道实测（2026-09-02）
| 通道 | 结果 |
|:--|:--|
| 直连 github.com | ❌ Connection reset |
| ghproxy.net 镜像 | ❌ SSL 证书过期 |
| ghfast.top 镜像 | ❌ 无响应 |
| **gh-proxy.com 镜像** | ✅ 可用（clone 1142 文件 100% 成功） |

## 修复
```bash
# 两条 insteadOf 都要配（注意用 --add，否则后一条覆盖前一条）
git config --global --add url."https://gh-proxy.com/https://github.com/".insteadOf "git@github.com:"
git config --global --add url."https://gh-proxy.com/https://github.com/".insteadOf "https://github.com/"
```

## 正确装市场流程
```bash
# 1. 装市场（注册目录）——用标准格式的 obra/superpowers-marketplace，别用 ComposioHQ
/plugin marketplace add obra/superpowers-marketplace
# 2. 装插件（下载技能）
/plugin install superpowers@superpowers-marketplace
```

## 结论
- git config 多值规则默认覆盖，配多条 insteadOf 必须 `--add`
- 装 Claude Code 插件/市场，国内环境要配 SSH + HTTPS 两条镜像重写
- 市场格式认 `.claude-plugin/marketplace.json` 在仓库根目录；装市场 ≠ 装插件，顺序不能反
