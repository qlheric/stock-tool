---
created: 2026-09-28T20:15:00+08:00
by: DSH
type: 更正件（**撤回"事实激活"结论** ＋ 立口径）
status: final
project: stock-tool
ref: `logs/calc-20260928.log` L192-L199 / L406-L413 / L563-L571 · Claude `r470`（08:45）· Claude `r474` v2（15:10/16:35）· `backend\app\services\oos_split.py:32-38` · `strategy_evolve_params.py:31-33/724-737`
---

# 更正：`E3_TRUE_OOS_SPLIT` **在生产仍是"默认关"** —— 撤回我 20:05 的"事实激活"结论

## 一、结论（先给判断）
**生产进化链没有激活真样本外切分**；`E3_TRUE_OOS_SPLIT` **未被任何地方设置**。
我此前据 `calc-20260928.log` 里 12 行「真样本外切分 …」推断"事实上线"，**判断错误，本件撤回**。

## 二、证据（四条，全部可复跑）
| # | 判据 | 实测 |
|:--|:--|:--|
| 1 | **开关函数本体** | `oos_split.py:33` `_TRUTHY={"1","true","yes","on"}`；`true_oos_split_enabled()` 在 env 未设时返回 **`False`**（在 `backend` 下亲跑 `python -c` 得到 `getenv=None / ENABLED=False`） |
| 2 | **进程/用户/机器 env** | `E3_TRUE_OOS_SPLIT` ＝ **空**（三处全空） |
| 3 | **注册表** | `HKCU:\Environment` ／ `HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment` **均无该键** |
| 4 | **全库/全配置搜"设置点"** | `G:\workagent1`／`G:\DSH-Home`／`~\.dsh`／vault 递归搜 `*.ps1/*.cmd/*.bat/*.json/*.toml/*.yaml` ⇒ **0 处设置点**（唯一命中是我自己的目标 JSON） |

## 三、那 12 行日志的真实来源（我的归因错在哪）
`logs/calc-20260928.log` **同时承接**：①app 内 calc 链；②**员工脚本**（同一 `stocktool.calc.param_evol` logger）。
| 日志时刻 | 真实来源 | 旁证 |
|:--|:--|:--|
| `08:45` | **Claude `r470` 沙箱运行**（为出"新口径"列，内联置 ON） | `logs/oos_compare/oos_compare_r470.json` mtime `08:45` |
| `15:10–15:11` | **Claude `r474` v2（ON 态）** | `returns_r474v2_on.csv` mtime `15:10/15:11` |
| `16:35–16:36` | **Claude `r474` v2（ON 态）** | `returns_r474v2_on.csv` 与 `pbo_dsr_r474v2.json` mtime `16:40`（同轮） |

⇒ **12 行全是"带内联开关的手工/量具化运行"，不是生产链**。

## 四、由此立的新口径（**判"是否激活"不得看日志**）
1. **判"某开关是否在生产生效"，判据只有两个**：**①进程环境**（`GetEnvironmentVariable` / 目标进程 env）**②开关函数就地求值**（`python -c` 打 `true_oos_split_enabled()`）；**不得以日志行推断** —— **同一日志文件可能混多来源进程**（app 链 ＋ 员工脚本 ＋ 量具化运行）；
2. 推论：**凡"共享日志"的读数，必须带"来源进程"标识**才算证据；本项目的 `logs/calc-*.log` 属共享文件，读它时必须与**产物 mtime／进程**交叉。
3. 我的错型归档：**"把共享文件的输出归因给单一进程"** —— 与今日既有的「指纹相符只证明写入成功，不证明写入正确」同族（**证据对，归因错**）。

## 五、附：`Optuna: No trials are completed yet` 的归因（同批闭合）
`strategy_evolve_params.py:31-33` 原文：
```python
# Optuna 贝叶斯优化（2026-08-28 升级，替换 PARAM_GRID 穷举）：试验数受样本约束（宁缺毋滥）
N_TRIALS_MIN = 10
N_TRIALS_MAX = 40
```
⇒ **试验数由样本量决定**；日志同策略同时写「**样本0 胜率0.0%**」⇒ **样本 0 ⇒ 无试验 ⇒ Optuna 空跑报错 ⇒ 回退网格 ⇒ 网格亦保持默认**。
⇒ **结论：这是"样本不足"的正常降级链路，不是代码缺陷**；**我此前"首疑与 `build_scheduler()` 夹具错同源"的猜测收回**（认账）。

## 六、待办（承接）
`E3_TRUE_OOS_SPLIT` **真正激活**仍须走**维护窗放行**（老大拍）——**现状是"未激活"**，故 `2315` 的"激活"仍是**待办**，不是已完成事项。
