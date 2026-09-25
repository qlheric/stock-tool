"""落库补录：INDEX 双登记 + Tasks.md 团队动态增量（obsidian-collab §5/§6 铁律）"""
import sys, io, os, re

sys.stdout.reconfigure(encoding='utf-8')
REPO_IDX = r'G:\workagent1\stock-tool\knowledge\INDEX.md'
VAULT_IDX = r'G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge\INDEX.md'
TASKS = r'G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\Tasks.md'

# ── 1) 仓库侧 INDEX：分类表加一行 + 更新日志 ──
t = open(REPO_IDX, encoding='utf-8').read()
row = ('| **胜率攻坚三件套**（方向/环境闸门/退出规则 + 参数锁档 + 样本外证据） '
       '| decisions/2026-09-11-winrate-methodology、`backend/app/services/{regime_service,direction_filter,exit_rules}.py`、'
       'scripts/dsh_{combo_oos_validate,combo_sensitivity}.py |')
if 'winrate-methodology' not in t:
    anchor = '| **工具/依赖选型**'
    i = t.rfind(anchor)
    j = t.find('\n', i)
    t = t[:j + 1] + row + '\n' + t[j + 1:]
    open(REPO_IDX, 'w', encoding='utf-8').write(t)
    print('仓库 INDEX：已登记 winrate-methodology')
else:
    print('仓库 INDEX：已存在，跳过')

# ── 2) Vault 侧 INDEX：按日志风格追加 ──
v = open(VAULT_IDX, encoding='utf-8').read()
line = ('- 2026-09-11（凌晨胜率攻坚）：decisions/2026-09-11-winrate-methodology.md（**三件套决策**：低量能方向 + '
        '环境四态闸门（滚动分位）+ 固定止损/无止盈；含分段样本外与参数敏感性证据）+ `backend/app/services/regime_service.py`'
        '·`direction_filter.py`·`exit_rules.py`（**24 单测全过**）+ scripts/dsh_combo_{oos_validate,sensitivity}.py（可复跑）'
        '——**结论：现状追涨方向两段样本外均巨亏（累计 −85%/−56%），换方向+闸门+止损后波段线/长线线三条件达标，短线线胜率差 2.1pp**')
if '2026-09-11（凌晨胜率攻坚）' not in v:
    open(VAULT_IDX, 'w', encoding='utf-8').write(v.rstrip('\n') + '\n' + line + '\n')
    print('Vault INDEX：已登记')
else:
    print('Vault INDEX：已存在，跳过')

# ── 3) Tasks.md 团队动态增量 ──
sec = '''
## 📌 增量（2026-09-11 凌晨 · 胜率攻坚三件套 + 提速机制，全员必读）

**一、胜率攻坚（DSH 亲验 + 老大令"现在就做"）**
- **判决**：现状"追涨型"方向在**两段样本外**均巨亏（train 累计 −65.6% / valid −56.3%）→ **方向错是胜率不达标第一原因**；换"低量能"方向 2 年 +105.9%（含 0.2% 成本）。
- **三件套**：①方向（低量能）②环境闸门（四态·滚动分位；冰点/退潮不出手）③退出（固定止损、无止盈）。组合后 **波段线/长线线三条件达标**（波段 H5/−8%：胜率 47.5%/盈亏比 1.78/E(R)+1.23%；长线 H10/−5%：43.0%/2.01/+1.33%）；**短线线 50% 胜率差 2.1pp 未达标**。
- **已交付**：3 个生产模块 + 24 单测（`regime_service`/`direction_filter`/`exit_rules`）+ 10 个亲验脚本；决策文件 `knowledge/decisions/2026-09-11-winrate-methodology.md`。
- **影响与对接**：**Claude Code** 按 `20260911-0125`+`0155` 接入三入口/止损字段/影子模式；**WorkBuddy** 评分器加方向一致性+成本口径+环境分层（`20260910-2338`/`2348`）；**豆包** 仪表盘 v2 设计（`20260910-2340`）。

**二、提速机制（老大 23:1x"不要等待、即可派发"）**
- **事件驱动唤醒**：`G:\workagent1\dispatch_watcher.ps1` 监听派单总线，**派单落盘秒级拉起 Claude Code 轮询器**（实测多次，平均 3 分钟闭环）；保活 timer job 每 10 分钟探活。
- **平台类补偿提速**：wb 两条 automation 每小时→**每 15 分钟**（DSH 改库）+ 外部节拍器 `wb_speedup_tick.ps1`（每 10 分钟推下次触发）；豆包 cron 改每 15 分钟/全天（老大操作）。
- **执行纪律 v3**：即到即办、允许并发多单、干完立刻回执不攒批、无活静默退出；加班窗口 07:00–02:00（原 08:00–22:30）。
- **踩坑留档**：①PS5.1 下 `.ps1` 丢 BOM/变 LF → here-string 解析失败、脚本秒退不写日志（**必须用 PS5.1 本体验证**）②守护进程函数里写 `Write-Output` 污染返回值导致重试逻辑静默失效 ③"因忙跳过"不能记成"已处理"否则永久漏唤醒。

**三、口径自我更正（DSH）**
- 环境四态：**采纳 Claude Code 的分位校准口径**，DSH 原 ad-hoc 阈值版（把 41% 天数判成退潮）作废。
- 数据事实：`kline_daily` 价格为连续（前复权）口径、`adj_factor` 恒 1.0 → 止损不会因除权跳空误触发（1740 笔对照 0 差异）；**DSH 先前"必须后复权"的红线更正**；**绝对价格不可作因子/阈值**。

**四、双同步修复**：仓库侧 ↔ Vault 侧知识库双向补齐 **11 项**漂移（含 09-09 两件未同步到 Vault、6 件仅存于 Vault）→ 现双侧 0 差异（脚本 `scripts/sync_knowledge_mirror.py`，可复跑）。
'''
tt = open(TASKS, encoding='utf-8').read()
if '2026-09-11 凌晨 · 胜率攻坚三件套' not in tt:
    open(TASKS, 'w', encoding='utf-8').write(tt.rstrip('\n') + '\n' + sec)
    print('Tasks.md：已追加增量段')
else:
    print('Tasks.md：已存在，跳过')
