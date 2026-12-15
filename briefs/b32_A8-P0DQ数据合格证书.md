# b32 · A8 · P0-DQ 数据合格证书（最小落地）

- 发起：DSH，2026-12-16（按 Antigravity 交叉审计方案：E3 收口 → A8 → A2 阶段1 → B3 轻量）
- 依据：`knowledge/decisions/2026-10-10-进化计划调整-数据合格优先-dsh.md`（P0-DQ 老大已拍「设」）、
  `knowledge/schedule.md:34`（pending，due 2026-10-31 已逾期）

## 做了什么

| 件 | 内容 |
|---|---|
| 模型 | 新增 `backend/app/models/dq_certificate.py`（表 `dq_certificate`：cert_date / passed / checks_json / residuals_json / repro_cmd / created_at），注册于 `models/__init__.py` |
| 服务 | 新增 `backend/app/services/dq_certificate_service.py`：调既有数据健康尺 `G:/workagent1/scripts/dsh_data_health_check.py --json`（只读子进程），`summarize()` 归并数；落 `logs/dq_certificates/dq_cert_<date>.json` + DB 一行（同日重跑覆盖） |
| 接线 | `jobs.job_daily_check` 追加 `_safe("数据合格证书", _run_dq_certificate)` |
| 测试 | `backend/tests/test_dq_certificate.py` 6 条：clean 绿、A 红、B 提示不计 / 确证计、C、E、量具坏红、真跑绿 |

## 口径（照 10-10 决策件 P0-1 收口）

- 真缺陷 = A 整列空缺 + C 重复行 + E 缺日 + B 同码后缀「是否缺陷为真」；
- B 的同码提示（如指数 .SH/.SZ 不同值）**只提示不计缺陷**；
- E_整表无数据 只提示；**量具自身坏（rc 非 0/1 / JSON 解析失败）⇒ passed=False**。

## 验收

- 全量 pytest：**1043 passed**（1037 + 6 新）
- 真跑一次（2026-12-16 02:30）：耗时 **233s**；**passed=False，defects=15**
  - A=1：`strategy_evolution_replay.win_3d` 2026-12-07 整列 NULL（5204/5204，上一日 2034/5203）
  - C=5：`consensus_forecast` 2026-10-14 同码 3 次重复（000001.SZ 等）
  - E=9：多表缺 2026-12-15（futures_daily、lhb_*、north_flow_daily…）等；pledge_profile 覆盖 2/10
  - B 提示 3（无确证缺陷）
- 落库：已 `create_all` 建表并写入 2026-12-16 那一条（passed False）

## 注意

- 数据健康尺要跑 233s ⇒ 21:00 `job_daily_check` 链会多 ~4 分钟（顺序在末尾）。
- `dq_certificate` 新表已手动 create_all 建好；以后模型新增须重启才会自动建。
- 未做：把证书「引用」接进战报/决策件的强制门（后续）。

## 回滚

删 `dq_certificate_service.py` / `dq_certificate.py` / 测试，去掉 jobs 两行；快照 `jobs.py.bak-dsh-r20-20261216`、`models/__init__.py.bak-dsh-r20-20261216`。
