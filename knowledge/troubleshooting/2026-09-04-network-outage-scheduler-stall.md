---
date: 2026-09-04
tags: [troubleshooting, 断网, 调度停摆, watchdog]
summary: 9-04 13:35 起 DNS 级断网，盘中刷新重试风暴堵死调度线程池 → 14:30 尾盘宝错过；watchdog 15:02:33 检测 alive 标记过期 5253s 自动重启，15:04 网络恢复。快讯已补 64 条；尾盘宝走"K线→补生成"路径（posttrade 后）。
---

# 2026-09-04 断网 + 调度停摆处置记录

## 时间线（证据：logs/watchdog.log）

| 时间 | 事件 |
|---|---|
| 13:35:36 | 断网开始（DNS 解析失败：quotes.sina.cn / api.waditu.com / finance.sina.com.cn 均 getaddrinfo failed） |
| 13:35-13:58 | 盘中刷新任务重试风暴（get_kline_minute 每股 3 次重试），**调度线程池被堵死**；13:36 起盘中刷新 skipped（max_instances） |
| ~13:58 | 日志完全静止（线程池挂起） |
| 15:02:33 | watchdog 检测 scheduler alive 标记过期 **5253s**，判定疑似停摆 → 自动重启服务（D7 心跳机制实战生效 ✅） |
| 15:02:44 | 服务启动完成（31 路由 + 前端 + 调度器注册），此时网络仍断（启动时 trade_cal 等失败重试） |
| 15:03:09 | 最后一批网络失败 |
| 15:04:10 | 网络恢复（腾讯源 200） |

## 影响面

| 项 | 状态 | 处置 |
|---|---|---|
| 早盘宝 9:26 | ✅ 正常（10 只，断网前完成） | 无 |
| 盘中刷新 13:36-14:00 | 跳过/失败 | 盘中数据无回放价值，不补 |
| **尾盘宝 14:30** | ❌ 错过（当日 0 条） | 收盘补生成路径：posttrade K线 → run_tail_screen_history |
| 快讯 13:35-15:05 | ❌ 缺 1.5 小时 | ✅ 15:05 手动 update_news_flash(limit=200) 补回 **64 条**（拉取 200、过滤 42） |
| K线/情绪/指标 | 正常节奏（15:35/20:15/20:30 未到点） | 15:35 posttrade 自动 |
| 实时行情 | 断网期间无 | TTL 缓存 + 服务重启自动恢复 |

## 处置动作（DSH 15:04-15:10）

1. 快速诊断：腾讯源 OK / health 8765 OK / watchdog 已重启。
2. 查缺口：tail_pick 今日 0 条、news_flash 13:35 后 0 条、其余正常。
3. ✅ 快讯补拉（64 条入库）。
4. ⚠️ 首轮 tail 补生成 0 只——原因：`run_tail_screen_history` 用**当日收盘 K 线**重建快照，而今日 K线未入库。
5. ⚠️ 手动 fetch_daily_kline_safe(5) 发现窗口=08-31~09-03（今日 bar 源上未发布，每股 +0），且互斥锁 TTL 4h 会阻塞 15:35 posttrade → **立即 kill**。
6. 改走设计路径：等 15:35 posttrade 拉今日 K线 → 15:46 跟进脚本自动补尾盘宝（scripts/tmp_followup_recover.py，后台 pwsh-11）。

## 收尾状态（19:31 最终）

- ✅ 今日 K线 5541/5555 入库（99.7%，19:26 第二轮补拉完成，成功 5555 失败 0 写入 1261 行）。
- ✅ 快讯补回 64 条（15:05）。
- ⚠️ **尾盘宝补生成完成但 0 只达标**：5541 扫描 → 80 候选 → 全部未过 70 分硬门槛（盘后重建快照缺主力资金/换手等实时字段 → 快照分偏低，宁缺毋滥按设计不降门槛）。情绪闸门 gate=null（当日情绪 20:15 才落库，不可得→放行，非闸门拦截）。
- 🔧 补生成过程踩坑：15:06 空跑已把"0 只"结果**锁盘**（tail_2026-09-04.json），19:26 再跑被幂等跳过返回旧空结果 → 删锁重跑才出真实结果。**改进候选：空结果不应锁盘（或锁内标注"数据未就绪"），避免"空手锁死重试"。**

## 经验教训

1. **重试风暴会堵死调度器**：13:35 断网后盘中刷新每股 3 次重试 × 逐股串行，线程池占满 → 后续任务全部 skipped/挂起。可改进方向：重试限流（如每秒 N 次）、断网熔断（连续 N 次 DNS 失败→暂停任务队列）。
2. **watchdog D7 机制实战有效**：停摆 87 分钟被自动重启（30min 冷却内一次到位）。虽不能防错过任务，但保证了服务最终自愈。
3. **尾盘宝补生成的正确顺序**：K线先入库 → 再 run_tail_screen_history。直接跑会得 0 只空结果（非数据源故障）。
4. **手动补拉注意互斥锁**：fetch_daily_kline_safe 锁 TTL 4h，会与 posttrade 抢锁；手动补拉前先确认目标窗口含今日，否则 kill 等 posttrade。
5. 快讯补拉幂等（upsert），可放心重复执行。
6. ⚠️ **死锁事故（15:40 追加）**：15:06 手动补拉被 job_kill 强杀 → `finally` 清理未执行 → `kline_fetch.lock` 残留（进程已死、TTL 4h 不感知进程死活）→ 15:30 完整性检查触发的补拉、15:35 posttrade 日K阶段、15:40 心跳补拉**全部"锁存在，跳过"**。处置：确认 pid 不存在后手动删锁。**教训**：kill 补拉任务前先记锁文件；锁机制可改进为"锁内 pid 存活检查"（进程死了锁自动失效），值得立候选任务。

## dsh-timer-agent 安装记录（22:0x，老大拍板"战报后装"）

- 目标：host 常驻 cron 引擎，按时间表触发真实 agent 会话（根治"闹钟只能叫醒、延迟反应"问题）。
- 波折：①market_install 首装 GitHub HEAD 超时（今日网络）②直连重试装一半被 pnpm `ERR_PNPM_IGNORED_BUILDS` 拦 ③排查发现 **`pnpm-workspace.yaml` 的 allowBuilds 表里 @google/genai/protobufjs 值是前人留的占位符 "set this to true or false"** → 改 true 后安装成功（exit 0）。
- 手动补的配置：package.json 加 `pnpm.onlyBuiltDependencies` + bundles 数组加 `dsh-timer-agent`；锁文件 settings 同步。
- 状态：插件文件已就位（lib/src/cordis.patch.yml 完整），既有 11 个插件验证无损；**待重启 harness 生效**。
- 教训：装插件报 IGNORED_BUILDS 时先查 pnpm-workspace.yaml 的 allowBuilds 占位符，再查 package.json/lockfile。
