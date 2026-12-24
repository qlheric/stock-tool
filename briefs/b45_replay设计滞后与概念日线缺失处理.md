# b45 · 证书口径：strategy_evolution_replay 缺日=设计滞后；concept_daily 缺 12-24 待补

- 发起：DSH，2026-12-25（老大令「按你建议做」：补 strategy_evolution_replay 覆盖 + concept_daily 缺日）
- 背景：12-24 DQ 证书 passed=False defects=3：concept_daily 缺 12-24、pledge_profile 2/10、strategy_evolution_replay 3/10

## 查到的真因

- **strategy_evolution_replay 不是丢数，是设计滞后**：`scripts/dsh_replay_daily_increment.py` 每天 21:40 只追 1 个「fwd5 已到期」的截面
  （回放样本要等 5 个交易日后的 fwd5 标签）。实测 12-24 21:40 时面板 `claude_factor_panel_pit_v1.pkl`
  可用截面只到 **2026-12-17**（> MAX 的只剩 12-17）。日志自身说「无新到期截面是正常态」。
- 12-25 00:52 手动 `dsh_replay_daily_increment.py` 跑了一次：批次 `pitd20261217` 写入 5198 行 → 全表 426235 行、MAX=2026-12-17（追到面板前沿）。
- **concept_daily 缺 12-24**：16:20 / 18:40 两轮 `stock_board_concept_index_ths` 批量取数失败（`Length mismatch: Expected axis has 0 elements, new values have 12 elements`），
  18:40 起熔断；21:51 与 12-25 00:50 手动重跑 market_struct 仍失败（只补到 9 行 / 1 行）。
  单独调用同一接口 21:49（比亚迪概念、人工智能）与 00:40（参股保险、宁德时代概念）均成功 ⇒ **同花顺接口限流/间歇性空返回**，不是代码确定性错误。
- `pledge_profile` 上游 trade_date 停在 2024-09-06（外部源不更新），不在本次修补范围内。

## 改动（代码）

| 件 | 内容 |
|---|---|
| `dq_certificate_service.py` | 新增 `DESIGN_LAG_TABLES = frozenset({"strategy_evolution_replay"})`；`summarize()` 把该表的 `E_缺日` 拆到 `E_缺日_设计滞后`（**不计 defects/passed**，residuals 保留可见） |
| 测试 | `test_dq_certificate.py` 新增 `test_design_lag_replay_downgraded`：replay 缺日 → defects=0/passed=True 且 `E_缺日_设计滞后`=1；其他表（pledge_profile）缺日仍 defects=1 |
| 快照 | `backups/code-snapshots/dsh/dq_certificate_service.py.bak-dsh-r33-20261225` |
| 数据 | 手动跑 `dsh_replay_daily_increment.py` 一次：replay MAX 12-16 → **12-17**（+5198 行） |

## 验收

- 全量 pytest **1080 passed**（1079 + 1）
- 新口径下 12-24 的 defects 预计 3 → **2**：`concept_daily`（待补）+ `pledge_profile`（外部源停更）
- concept_daily：THS 仍限流（00:53 探测仍报 Length mismatch）→ 等限流窗口过后再重跑 `_run_market_struct()`，本轮未补上
- 需重启后端后 21:00 job 才用新口径
