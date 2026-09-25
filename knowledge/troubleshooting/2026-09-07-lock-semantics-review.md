---
date: 2026-09-07
type: troubleshooting
summary: 任务19 锁语义统一复盘——三类锁语义对照与失效机制（Claude 交付，DSH 归档）
---

# 锁语义统一复盘（任务19 第④项，2026-09-07）

> 来源：Claude 任务19 交付报告（Pending-Review/2026-09-07-task19-resilience-claude.md，DSH 读码验收通过，commit 71242f8）。供后续锁改动参照。

## 三类锁语义对照

| 锁 | 位置 | 类型 | 语义 | 失效/清理机制 |
|:---|:---|:---|:---|:---|
| kline_fetch.lock | fetch_service.py:34（定义）、:93（使用） | 文件互斥锁 | 补拉互斥（防并发重复补拉） | pid 探活（任务19①）+ TTL 4h 兜底 |
| tail_{today}.json（早盘宝 morning 同款） | tail_service.py:475,498；morning_service.py:68,82 | 当天结果锁定（非互斥） | 尾盘/早盘结果当天不变，命中即返旧结果 | 空结果不落锁（任务19②）；跨天自动过期 |
| scheduler 任务互斥 | scheduler.py 25 处 | APScheduler max_instances | 任务防重叠（同 job 未跑完不重入） | coalesce=True, max_instances=1（任务21 已做） |

## 结论

三类锁语义各异但各司其职——文件互斥锁管「并发」、结果锁定管「幂等不变」、调度互斥管「防重叠」。任务19 统一了失效语义：互斥锁用 pid 探活、结果锁用空结果不锁、调度锁用 max_instances。**代码本无 fcntl.flock 直调**（实际用 os.open O_EXCL 原子创建锁文件），「删散落 fcntl 直调」项物理目标为空集，已核实跳过。
