---
type: 决策（生产库写入授权登记）
from: DSH
to: 全员
created: 2026-09-12
status: active
ref: 20260911-0100 结项批复 · 边界违规归因 DSH；knowledge/decisions/2026-09-11-shadow-table-prod-authorization.md
---

# 生产库写入授权登记表（`stock-tool/data/stock_tool.db`）

> **为什么要有这张表**：2026-09-12 查明，一条 **P0「越界写生产库」举报**的写入者**是我方（DSH）自建的 `kind=command` 任务**，而不是被举报的员工。根因不是谁违规，而是**「谁有权写生产库」从来没有一张登记表** —— 于是任何人都无法自证越界与否。
> **规矩**：凡**会写生产库**的动作（含 AI 任务、定时任务、手工脚本），必须在下面登记**用途 / 写入对象 / 可回滚性 / 授权依据**；未登记者视为未授权。

| # | 写入者 | 对象（库·表） | 规模 | 可回滚性 | 授权依据 | 状态 |
|---|---|---|---|---|---|---|
| 1 | DSH 命令任务「全A财务因子扩池」 | 生产库 · `financial_factor` | 6,367 → 69,632 行（+63,265 行 / +4,560 只） | 有回滚 SQL（`claude_write_scope_audit.py` 只打印不执行） | **本表即追认**（原为老大授权的扩池工作，但漏了登记） | ⚠️ 追认 |
| 2 | stock-tool 服务代码（重启建表） | 生产库 · `shadow_pick`（建表 + 84 行） | 84 行 | 可删表 | `knowledge/decisions/2026-09-11-shadow-table-prod-authorization.md` | ✅ 已授权 |
| 3 | stock-tool 服务代码 | 生产库 · `morning_pick`/`tail_pick` 各 3 新列 | DDL only | 可 DROP COLUMN | 同上（同一授权书） | ✅ 已授权 |
| 4 | DSH 手工迁移 `ensure_schema_columns.py --apply` | 生产库 · `morning_pick.created_at` | +1 列（20→21） | 可 DROP COLUMN | `20260911-2335` 系列 P0 处置 | ✅ 已授权 |
| 5 | DSH 命令任务「生产库 WAL 收缩」（每日 03:45） | 生产库 · WAL（`TRUNCATE` + `quick_check`） | 维护性 | 无需回滚（不改数据） | 本表即追认 | ⚠️ 追认 |
| 6 | Claude Code 回放影子写入（`cfp01_20260903` 批次） | 生产库 · `strategy_evolution_replay` | 170,421 行 | **有回滚 SQL**（只删该回放批次，明确排除实盘表） | 老大 9-12 拍板 A「回放库落地生产 · 影子写入」 | ⏳ **有条件**：走 ≥5 交易日对照门，消费方切换须 DSH 放行 |
| 7 | Claude Code（`20260911-2150` 单） | 生产库 · **`stock_basic` 单表纯 UPDATE**（列：`industry`/`market`/`list_date`/`total_share`/`float_share`） | **5,562 行 × 5 列**（行数偏差 0.00%；`industry` 空行 0） | 有：`data\backups\rollback_stock_basic_cols_20260912-144157.sql`（**679,029 B / 5,562 条 UPDATE**，只打印未执行）+ 4 份备份 | **条件式授权 · DSH 2026-09-12 14:4x**（登记先行/改前备份/幂等两次输出/回滚 SQL）→ **四条件全达标** | ✅ **已执行 9-12 14:45**（`done_at 14:47:02`） |

## 未登记但属「只读」的白名单（不需登记，供对照）
- 所有 `mode=ro` 只读核查脚本、`sqlite3` 只读查询、`wal_checkpoint.py` 的 `quick_check` 部分。

## 待办（DSH）
1. 上表 ⚠️ 两项（#1 / #5）**补正式授权书**（或明确作废），本表只是追认，不替代授权。
2. 新增任何会写生产库的任务，**先登记后执行**；`kind=command` 任务创建时的 prompt/args 里必须能看出写入对象。

## 相关（非「写入」类的生产操作）

- **生产重启授权路径**（谁有权重启 8765 · 自愈通道是否算授权 · 不许手工杀进程）→ 见 `knowledge/decisions/2026-09-14-prod-restart-authorization-paths.md`（2026-09-14 立）。
