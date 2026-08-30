---
date: 2026-08-29
tags: [b19, morning_dim, tail_dim, 维度下发, 权重冻结, 重构丢失, D6]
summary: 发现 b19 两级架构重构（8-28 晚）丢失了 morning_dim 维度权重的下发循环——维度权重自 8-28 20:36 (round 3) 起冻结不再更新（23:09 round 4 未触及维度行）。8-29 恢复下发并新增 tail_dim（D6①），两组维度共用同一下发路径。
related: [two-level-launch, morning-evol-rebuild]
---

# b19 重构丢失 morning_dim 维度下发（2026-08-29 发现并修复）

## 现象
- 查 strategy_skill_weight：morning_dim:* 行（10 维度 × 2 环境）`updated_round=3`、`last_updated=2026-08-28 20:36:54`；
- 同日 23:09 的进化轮（round 4）更新了 morning 整体层（独立/1.0），**未触及任何维度行**。
- 意味着维度权重已冻结：后续进化无论维度胜率如何变化，选股侧读到的 tail/morning 维度权重永远停在 8-28 20:36 的值。

## 根因
b19 重构（8-28 20:30-21:30 上线）把维度下发循环弄丢了：
- `run_evolution_round` 分组时把维度放在 **board 槽位**（`key = (env, f"morning_dim:{dim}", r.strategy_type)`）；
- L2 循环只按 `(env, stype)` 汇总写 board='全部'（stype 仍是 "morning"）；
- L1 循环显式跳过 `board.startswith("morning_dim:")`；
- **没有任何循环把维度组写回 strategy_type='morning_dim:xx'** —— 8-26 建立的维度下发路径在重构中消失。

## 修复（2026-08-29，D6① 一并处理）
在 L1 循环之后新增"功能能力维度下发"循环：
```python
for (env, board, stype), items in groups.items():
    if board.startswith("morning_dim:") or board.startswith("tail_dim:"):
        _upsert_weight(env, "全部", board, items, min_samples=0)
```
- 写回形状与旧数据一致：`strategy_type=维度名, board='全部'`（get_strategy_weight 读取路径不变）。
- min_samples=0：维度样本少时由 `_status_for` 判"观察 0.8"，不写死噪声。
- `_upsert_weight` 内 eval_base 补充 `tail_dim:` → "tail"（tail 周期窗口 3 日）。
- 同步新增 tail 维度分组（仿 morning）、仪表盘两处排除 `tail_dim:%`。

## 教训
- 重构时"唯一闭环范例"（morning_dim）的完整链路（记录→分组→下发→读取→加权）必须全链回归；
- 维度行有 updated_round/last_updated 字段，可用于事后审计"哪轮更新了哪些行"——本次正是靠它定位冻结时点。
