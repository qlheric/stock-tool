---
type: 决策（三线口径唯一真源）
from: DSH
to: 全员（CB-Worker 执行）
created: 2026-09-12
status: active
ref: 2026-09-12 战报三线数字 vs trading_style.LINE_TARGETS 实算的对账
---

# 三线口径唯一真源 = `trading_style.py`（发现并处置「第三套自造分组」）

## 一、发现（2026-09-12 DSH 对账）
`G:\work1\scoreboard\scoreboard.py:989-1026` 自己写着「以 `trading_style.py` 为源头，勿双头维护」，
其 `HORIZON_META`（评估字段）与 `STRATEGY_HORIZON`（策略→五组线）**与源头逐条一致** ✓，
**但同一段又自造了第三套 `TRADING_STYLES` 三线分组，且自相矛盾**：

| 问题 | 证据（L1007-1012） | 与源头冲突点 |
|---|---|---|
| 一个策略同时进两条线 | `screener_momentum_mid` 同时在「短线」与「波段」集合 | 源头说它是 `mid` |
| 线归属被改写 | `screener_breakout` 进「短线」 | 源头说它是 `short_mid`（评估字段 pct_3d，不是 pct_1d） |
| 线归属被改写 | `industry`/`microdragon` 进「长线」 | 源头说 `industry=mid`、`microdragon=mid_long` |
| 线归属被改写 | `screener_quality_growth` 进「长线」 | 源头说 `mid_long` |

**后果**：战报「三线达标」数字（9-12 晚：短线 187 / 波段 204 / 长线 228 样本）与按源头实算
（短线 304 / 波段 310 / 长线 15）**不一致** ⇒ 「离盈利还差多少」的判断会跟着偏。

## 二、裁定
1. **唯一真源 = `stock-tool/backend/app/services/trading_style.py`**（`LINE_TARGETS` + `STRATEGY_HORIZON`）。
2. **禁止第三套分组**：`scoreboard.py` 的 `TRADING_STYLES` 必须**由 `STRATEGY_HORIZON` 派生**：
   - 短线 = `short` + `short_mid`；波段 = `mid` + `mid_long`；长线 = `long`（评估字段随之取该组的 `HORIZON_META`）。
3. **加派生一致性自检**（必做）：断言每位 `STRATEGY_HORIZON` 里的策略**恰好归入一条线**、且三线集合的并集 = 全部策略；违反即**报错退出**（不许静默）。
4. 达标判据沿用 `LINE_TARGETS`/`CRITERIA_OF`（判据 v2：短线取消胜率门槛、绑 strict 闸门；波段 45%、长线 40%；盈亏比>1.5、E(R)成本后>0）。

## 三、执行
- 由 **CB-Worker** 改 `scoreboard.py`（其文件），派单 `20260912-2245-codebuddy-three-line-caliber-unify.md`。
- 验证：用今日数据 `--force` 重跑，三线样本数/达标格子**要么等于源头实算、要么给出可解释的窗口差异**（不许再出现跨线重复）。
