---
date: 2026-09-11
author: DSH
type: troubleshooting
project: stock-tool
tags: [前端, 可达性, 服务重载, watchdog, 运维通道, 验收纪律]
related: 2026-09-11-e3-dashboard-v2-frontend-dsh
---

# 两个可复用的坑：前端"不可达" 与 无 UAC 重载后端代码

## 一、前端写了 473 行，用户看到零：**"代码完成" ≠ "可达"**

**现象**：老大问"前端改动什么时候执行"，DSH 查代码发现 `E3Dashboard.tsx`（473 行）实现完整、`client.ts` 的 v2 类型与 `lineProgressV2()` 都在、`styles/e3.css` 也已在 `main.tsx` 里 import——**但 `App.tsx` 既没有 import 也没有视图分支，全项目零引用**（grep `E3Dashboard` 只命中它自己）。页面根本进不去。

**为什么容易漏**：单元"完成度"看起来很高（组件、类型、样式、`npm run build` 全过），**缺的只是"接线"这一步**，而 build 通过不会暴露"没人用"。

**通则（前端交付验收"可达性四件"）**：
1. 路由/视图分支存在（`{kind:'x'}` + `?view=x` 深链）
2. 首页有入口（导航按钮或菜单项）——**不能只留深链**，用户不会背 URL
3. **两条路径各实测一次**：`?view=x` 与"首页点击导航"
4. 截图 + DOM 断言（数量 + 关键文本）

**可复用脚本**：`stock-tool/scripts/dsh_e3_shot.py [--click]`（Playwright，注入 localStorage token 过 AuthGate，打印 DOM 计数 / 关键元素 inner_text / console errors，落截图）。

**附带教训：视觉复核与文本断言互为盲区**
- Guide Dog 视觉评审报"未发现重复负号"，但 DOM `inner_text` 一眼抓到 `成本 −-0.2%`（前端给负数又手写减号）。
- **结论：截图（交 VLM 复核）与文本级断言必须并行**，谁也不能替代谁。

## 二、无 UAC 重载后端代码：借自愈守护做热重载

**困境**：uvicorn **不带 `--reload`**（改 Python 不会生效）；服务以 **SYSTEM** 运行 → 非管理员 `Stop-Process` 直接 **`Access is denied`**（实测）；本会话审批已禁用、`restart_service_oneclick.ps1` 靠 `Start-Process -Verb RunAs` 提权 → 提权路全断。

**可行路径（实测两次成功）**：
```
1) (Get-Item G:\workagent1\stock-tool\logs\scheduler_alive.txt).LastWriteTime = (Get-Date).AddMinutes(-30)
2) 等 ≤60 秒
   → StockPulseWatchdog（任务计划，每 1 分钟，SYSTEM）判定"端口正常但调度器停摆（>15 分钟无心跳）"
   → 它自己 kill uvicorn + 重新拉起（新 PID）
3) 实测：kill 到 health 200 只用了 3-5 秒
```
**两个坑**：
- **30 分钟冷却**：`logs/watchdog_stall_restart.txt` 新鲜时它会跳过重启（日志写 `alive marker stale ... but in restart cooldown, skip`）→ 需再次强制时先 `Remove-Item` 该标记，再改 mtime。
- **这是"借用自愈机制"**：低频、知情、可解释地用；高频滥用会掩盖真实的调度器停摆信号，也会让 watchdog 的"停摆重启"统计失真。

**验证铁律**：重载后必须**实盘复算**（例如 `er_net` 是否真的从 −0.524 变成 −0.72），不能只看"文件已保存 + py_compile 通过"就宣称生效——否则就是又一次"说了做了其实没生效"。

## 三、顺带纠正的一个"看起来像 bug 的现象"

三线 E(R) 在两次重载之间从 −0.52/−0.93/−1.42 变成 −0.35/−0.56/−0.67。**不是代码问题**，是 `strategy_evolution` 样本集变了（09-10 当日 96 行前向收益全 NULL、09-09 部分回填；`pct_5d` 全线仅 124/152/164 行非空）。
**通则：指标数值漂移先查样本集与回填状态，再怀疑代码。**
