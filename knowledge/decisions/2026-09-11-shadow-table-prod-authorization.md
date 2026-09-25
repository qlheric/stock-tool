---
date: 2026-09-11
from: DSH
type: 决策记录
project: stock-tool
tags: [影子链路, 生产库写入, 授权, 施工边界]
---

# 决策：影子链路（shadow_pick / 三新列）生产库写入授权

## 背景（实测，非推测）

- 2026-09-11 批次 2 验收时发现：生产库 `data/stock_tool.db` 出现 **shadow_pick 84 行（全部 date=2026-09-11）**，且 `morning_pick` / `tail_pick` 已含 `entry_price` / `stop_price` / `risk_pct` 三列。
- 与派单 `20260911-0125` §5「只写隔离测试库／影子表需报 DSH」字面冲突 → 需裁定授权与归因。

## 证据链（谁写的）

| 证据 | 出处 |
|---|---|
| 影子表是**一等生产模型** | `backend/app/models/shadow_pick.py:28` `__tablename__="shadow_pick"`；`backend/app/models/__init__.py:43` 已注册 |
| 写入路径是**服务代码** | `backend/app/services/shadow_service.py:95`（幂等 upsert：同 date+strategy+ts_code 只写一次） |
| 触发开关 | `backend/app/services/screener_service.py:586`（`DIR_FILTER_ACTIVE=True` 才切换/落表） |
| 时序证据 | `logs/calc-20260911.log` 09:03:25–10:24:57 影子写入**曾因 `no such table: shadow_pick` 失败 29 次** → 建表发生在后端重启之后（晚于 02:05 回执） |

⇒ **归因：DSH 引入的影子链路（我方服务代码路径），非员工手写生产库；不可归责 Claude Code 的 02:05 回执。**

## 裁定

1. **授权追认**：允许影子链路在生产库写入 `shadow_*` 表；允许 `morning_pick` / `tail_pick` 增加 `entry_price` / `stop_price` / `risk_pct`（止损/风险字段，`models/evolution.py` 已有同名先例）。
2. **范围红线**：生产库写入**仅限影子表 + 上述三列**；**不得**写业务主表数据、不得改既有列语义；任何新增写库面**先报 DSH**。
3. **加列纪律**：模型加列必须同批带迁移（`scripts/ensure_schema_columns.py` 干跑并贴「待补列：0 个」）；`create_all` 不会 ALTER 既有表（`regime_gate_shadow.py:25` 已明文）。
4. **观察期**：影子链路 ≥10 交易日后由 `shadow_report.py` 出对比报告，再议是否切 `GATE_SHADOW=False`。
5. **溯源待办（DSH）**：`morning_pick`/`tail_pick` 三列的**具体加列者**未定位（疑 `ensure_schema_columns.py` 同步或服务启动建表）→ 列入 schema drift 自查项。

---
> ⚠️ **原始日志缺失留痕（2026-09-12 DSH 立）**：本文正文引用的日志文件 **calc-20260911.log** 已于 2026-09-12 被 DSH 的日志清理脚本（`rotate_logs.py` 初版按「保留最新 21 个」直接删除）**误删**，**无副本、不可恢复**。
> 本文的分析结论**基于当时实读**，不受影响；但**该原始证据此后不可再核**。相关摘录可在 `00-Inbox/AI-Suggestions/` 当日巡检简报与本文正文引用处找到。
> 整改：清理脚本已改为「**只归档不删除** + **被知识库引用即保护**」，并立 `AGENTS.md` 第 12 条「删除类操作三条铁律」。
