# b44 · DQ 证书：concept_board / concept_member 的缺日降为「已知低价值残留」

- 发起：DSH 2026-12-22（老大答「降」）
- 依据：全仓核查——`concept_board` / `concept_member` 只被自己的 `/api/v1/concept/*` 路由读；
  `winning_pick` / 早盘宝 / 尾盘宝 / `strategy_evolution` 等**无任何策略引用**；
  前端也不调 `/concept`（概念热度走 `/market-struct/concepts` ← `concept_daily`，同花顺源正常 375 行）；
  2026-10-16 老大拍过「概念板块低价值」。

## 改动

| 件 | 内容 |
|---|---|
| `dq_certificate_service.py` | 新增 `LOW_VALUE_MISSING_TABLES = frozenset({"concept_board", "concept_member"})`；`summarize()` 把 `E_缺日` 里命中这两张表的拆出到 `E_缺日_低价值忽略`（**不计 defects / 不影响 passed**），其他表缺日照常计缺陷。residuals 也分出 `E_缺日_低价值忽略` 保留可见 |
| 测试 | `test_dq_certificate.py` 新增 `test_low_value_concept_tables_downgraded`：这两表缺日 → defects=0、passed=True；其他表（futures_daily/lhb_stock）缺日 → defects=2、passed=False |
| 快照 | `backups/code-snapshots/dsh/dq_certificate_service.py.bak-dsh-r32-20261222` |

## 验收

- 全量 pytest **1079 passed**（1078 + 1）
- 之后每日证书的 defect 数会少 2-3 条（concept 相关）；其余真缺陷照旧

## 注意

- 需**重启后端**后 21:00 的 `job_daily_check` 才用新口径；今天的证书行是旧口径（21:00 会重算覆盖）
