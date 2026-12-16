---
date: 2026-09-08
type: troubleshooting
status: 根因已定位（修复方案就绪，待实施）
summary: dsh-timer-agent 0.6.0 三缺陷根因定位（源码级）——孤儿执行/status 卡 running、pause-resume 假恢复、session id 同秒冲突；附 ASCII slug patch 丢失与 timeout 语义两个附加发现。DSH 9-08 空闲自学产出（读源码至 文件:行号）。
---

# timer 引擎三缺陷根因定位与修复方案（2026-09-08 DSH 源码精读）

> 学习产出：DSH 9-08 空闲自学（老大"今天没活了，开始学习"）——精读 `dsh-timer-agent@0.6.0` 引擎源码（`src/core/jobs.ts`、`src/core/schedule.ts`、`src/host/runner.ts` 625 行、`src/host/tools.ts`），定位 9-07 复盘 P2「timer 引擎三缺陷治本」的全部根因。源码位置：`C:\Users\<user>\.dsh\profiles\desktop\node_modules\dsh-timer-agent\{src,lib}`。

## 缺陷 1：孤儿执行 + status 卡 running（9-07 poller 卡死 6.5h / 17:24 孤儿的根因）

**证据链**：
- `runner.ts` `start()`（L119-128）：启动只挂 ticker + 事件订阅，**无恢复扫描**。
- 执行 settle 只由两条内存态路径驱动：①`onSessionEvent`（L578-592，依赖 `inFlight` Map 关联 session/event 的 `turn/end`）②`checkTimeouts`（L154-177，遍历 `inFlight` Map）。
- `inFlight` 是内存 Map（L104）。**dsh 进程重启/崩溃 → Map 清空、事件订阅丢失 → jobs.json 里未 settle 的 execution（无 endedAt）永远无人 settle → job.status 永久 `running`**。
- `requestRun`（L281）：`job.status === 'running'` 直接拒绝 → tick 永久跳过该 job → 值班链死锁。

**历史案例对上**：9-07 11:01 Claude poller 执行后 turn/end 未 settle → status 卡 running → 11:01-17:30 停摆 6.5h；9-07 17:24:23 Sweeper 孤儿执行（无 endedAt，至今挂账）；15:16 唤醒首班三 job 同 tick 触发（nextRunAt 停在过去 → due 判定一次性触发，非重放，设计正确）。

**修复**：`start()` 增加恢复扫描——启动时扫所有 job 最新 execution：无 `endedAt` 且 `startedAt` 早于 `now - max(timeoutMs, 兜底 30min)` → `settleExecution(…, 'failed', 'host restarted during run; execution orphaned')` + status 复位；`timeoutMs` 未设的孤儿按兜底上限处理，防止永不 settle。

## 缺陷 2：pause/resume 假恢复（9-07 三假恢复的根因）

**证据链**：`tools.ts` L299-316——pause/resume 只改 `schedule.enabled` + `nextRunAt`（resumeNextMs 锚定真实最后执行），**完全不动 `job.status`**。status 卡 running 的 job，resume 后 nextRunAt 已到未来点，但 tick 里 `requestRun` 的 running 检查仍然拒绝 → 假恢复。

**历史案例对上**：9-07 14:2x DSH pause→resume 三次假恢复；16:1x 组合拳（手动 status→done + next→未来点 + 重启）才真恢复——组合拳里"手动 status→done"正是补上了 resume 缺失的动作。

**修复**：resume 时若 `job.status === 'running'` 且最新 execution 无 endedAt → 先 settle 该执行（'failed'/'unknown'，error 注明 "resumed while orphaned"）+ status 复位，再重算 nextRunAt。

## 缺陷 3：session id 同秒冲突（坑 11 job id 冲突的根因）

**证据链**：`runner.ts` L468——`sessionId = timer-${slug(title)}-${ISO 时间戳截 14 位}`（精确到**秒**）。同秒并发触发（唤醒 catch-up 多 job 同 tick、或同标题多 job）→ 相同 sessionId → `agents.create` 抛 "session already exists" → 执行 failed。

**历史案例对上**：9-07 11:08:19 Sweeper failed（"session already exists"，job/session-id 冲突，自愈）；坑 11 job id ×2 崩溃。

**修复**：sessionId 追加随机后缀：`timer-${slug}-${时间戳}-${randomUUID().slice(0, 8)}`——保留可读前缀的同时消除同秒撞车。

## 附加发现 4：ASCII slug patch 已丢（坑 10 回归风险）

- 快照 §8（9-05）曾 patch slug 为纯 ASCII（lib/index.js:558 + runner.ts:40），并警告"插件升级会覆盖需重打"。
- 0.6.0 实测：`src/host/runner.ts` L42-45 slug 保留 CJK（`\u4e00-\u9fa5`），`lib/index.js` L663-664 同样保留 CJK——**patch 已被升级覆盖**。
- 中文标题 job（如「Claude 派单轮询器（每 30 分钟）」）的 sessionId 含中文 → 坑 10（非 ASCII header → undici ByteString → TRANSPORT 失败）风险仍在（当前未爆发，可能 harness 新版 undici 已容忍；风险未消除）。
- **修复**：重打 ASCII patch（slug 里 CJK 段落删除，中文标题只留 ASCII 部分或全转 slug 兼容字符）+ 上游提 issue。

## 附加发现 5：timeout settle 语义（15:16 唤醒首班"超时但简报已落"）

- `checkTimeouts` 超时 → `agent.cancel()`（best-effort 请求）+ settle failed。但 agent 可能继续跑完工作并落盘（9-08 15:16 轮撞 900s 被杀，但轮次 1 简报 15:31 已落盘）→ **状态 failed 与实际产物矛盾**（台账按"非静默失败"记录）。
- settleExecution 防重复 ✅（迟到 turn/end 不会 double-settle）。
- **修复（可选）**：值班 job（Sweeper）timeoutMs 从 900s 放宽到 1800s（唤醒首班全量积压扫描需要）；或引擎对"积压窗口首班"自适应宽限。

## 实施建议（9-08/9-09 排期）

1. 全部修复集中在一个 PR（core/jobs.ts 不动，改 runner.ts + tools.ts + slug）：
   - runner.ts `start()` 恢复扫描（修 1）
   - tools.ts resume 复位孤儿（修 2）
   - runner.ts sessionId 随机后缀（修 3）
   - runner.ts + lib slug ASCII 重打（修 4）
2. 测试：单元测试（jobs.ts 已有纯函数测试模式）+ 桌面端实测（重启恢复扫描 / 同秒并发触发 / resume 孤儿复位）。
3. 上游：dsh-timer-agent 是 `github:LouisHaoL/dsh-timer-agent`——修复提交后可提 PR 上游，避免 patch 跟随升级反复丢失（治本优于重打 patch）。
4. 风险：改引擎有值班链风险 → 动刀前 jobs.json 备份 + 非值班时段（周末）部署 + 改后对照（老版/新版各跑一轮）。

## 八、实施记录（9-08 16:4x-17:1x · 老大拍板"实施吧" · 已上线验证）

- **v1（16:5x 实施+第一次重启）**：lib 4 处 + src 5 处（恢复扫描 start 时跑一次+30min 兜底 / resume 复位 / sessionId 后缀 / slug ASCII）；备份 `index.js.bak-20260908-pre-fix` + `jobs.json.bak-20260908-pre-fix`。
- **行为验证抓到 v1 盲区（17:0x）**：重启前旧引擎启动的 16:52 执行卡 status=running → 17:05 轮被 skip-while-running 挡住；v1 扫描只在 start 跑一次、30 分钟兜底未到 → 永不 settle。**行为验证当场立功**（"文件改成功≠生效"铁律的价值）。
- **v2（17:0x 修复+第二次重启）**：恢复扫描改为**每次 tick 跑 + bootAt 分界**（`startedAt < 本进程启动时刻` = 孤儿 → 立即 settle failed，同 tick 内 status 恢复+补触发）；lib+src 双落，Electron-as-node 解析 ✅。
- **v2 验证通过（17:14）**：①17:24:23 与 16:52:32 两个孤儿均被自动 settle failed（"execution orphaned by previous host process (recovery scan)"）②17:14:22 ticker 恢复触发新执行 ③新 sessionId = `timer-dsh-inbox-sweeper-20260908091422-89e786b3`（纯 ASCII + 8 位随机后缀，修③④生效）。
- **待验证（自然发生）**：中文标题 job（Claude poller）17:30 轮 sessionId 纯 ASCII（slug 代码级已确认，运行时自然验证）。
- **回滚**：还原两个 bak 文件 + 重启桌面端即可。

*DSH · 2026-09-08 17:1x · 实施+验证闭环*

*DSH · 2026-09-08 16:4x · 空闲自学产出（源码精读）*
