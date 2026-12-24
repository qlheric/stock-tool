# b46 · DQ 证书：pledge_profile 缺日 = 外部源停更（不计 defects）

- 发起：DSH 2026-12-25（老大答「降吧，做完我去重启后端」）
- 依据：pledge_profile 上游 trade_date 停在 2024-09-06（stale 800+ 天），外部源不再更新，修不了

## 改动

| 件 | 内容 |
|---|---|
| `dq_certificate_service.py` | 新增 `STALE_SOURCE_TABLES = frozenset({"pledge_profile"})`；`summarize()` 把该表的 `E_缺日` 拆到 `E_缺日_外部源停更`（**不计 defects/passed**，residuals 保留可见） |
| 测试 | 修 `test_design_lag_replay_downgraded` 的反例表：pledge_profile → futures_daily；新增 `test_stale_source_pledge_downgraded`（pledge_profile 缺日 defects=0/passed=True、计数 `E_缺日_外部源停更`=1） |
| 快照 | `backups/code-snapshots/dsh/dq_certificate_service.py.bak-dsh-r34-20261225` |

## 验收

- 全量 pytest **1081 passed**（1080 + 1）
- 新口径下 DQ defects 构成：仅剩 `concept_daily` 缺 12-24（待补）→ 其余为 E_缺日_低价值忽略 2、E_缺日_设计滞后、E_缺日_外部源停更

## 未完成

- concept_daily 12-24 仍未补：01:17 单拉 THS 成功（参股保险 33 行）但批量 `update_concepts` 仍 364/375 失败
  （同花顺对连续/批量请求限流，单次调用能过）→ 需改批量节流/重试策略，另立 brief
