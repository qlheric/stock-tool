---
created: 2026-09-28T16:35:00+08:00
by: DSH
type: 决策件（`MIN_SAMPLES` 口径 · **老大 2026-09-28 拍「甲」，定稿**）
status: final
project: stock-tool
ref: `2315` 交付件 §四「另附一条待裁」· `Pending-Review/2026-09-28-r472-pbo-dsr-fourth-column-claude.md` §七 · 派单 `20260928-1620-dsh-claude-r472-reproducibility-gap.md`
---

# `MIN_SAMPLES` 口径裁定（甲）：**先激活、不动阈值、用真实读数决定**

## 一、先澄清一个量纲（否则会拍错）
`2315` 说的「**训练段掉到 `37/60`**」是**训练段天数**；而 `MIN_SAMPLES` 管的是**每组的命中样本数**。
⇒ **不同量纲**，**不能**由 `37/60` 推出"约 38% 的组会被跳过"。**本裁定按口径走，不按那个比例走。**

## 二、现状（实测）
| 项 | 值/出处 |
|:--|:--|
| `MIN_SAMPLES` | **`10`**（`backend/app/services/evolution_service.py:32`） |
| `ELIMINATE_MIN_SAMPLES` | **`20`**（同文件 `:34`） |
| 判据 | `样本 < min_samples ⇒ insufficient`（**显式"数据不足态"**）；`board:<板块>` 层用它防碎样本噪声；`win_rate_3d < 40 且 n ≥ 20 ⇒ 淘汰` |
| 引用面 | **88 处**（`strategy_evolve_params` 17／`master_strategy_service` 17／`evolution_service` 13／`line_progress_v2` 9 等）⇒ **它是一条贯穿全局的口径，不是单点常量** |

## 三、裁定（甲）
**`2315` 激活时：不动 `MIN_SAMPLES`，也不动 `ELIMINATE_MIN_SAMPLES`。** 分三步：
1. **补 `r472` 复算同构**（已派 `20260928-1620`，P2）—— 激活前必须清；
2. **灰度激活** `E3_TRUE_OOS_SPLIT`：**开关默认关** ⇒ **指定小窗开启**、留回滚（激活本身仍需老大在维护窗放行）；
3. **激活后第一轮：出「有多少组落进 `insufficient`」的实测读数** ⇒ **若确实大面积，再单条拍**是否动 `MIN_SAMPLES`（用数据决定）。

## 四、为什么否掉另两条
- **乙（按训练段长度比例缩门槛）**：**放宽噪声门** ⇒ 碎样本混进结论，**违背"数据不降门槛"**；且其失效表现是"**结论变多了**"，**事后极难发现**；
- **丙（连 `ELIMINATE_MIN_SAMPLES` 一起调）**：一个动作同改"入选门 ＋ 淘汰门" ⇒ **归因会混**，禁止。

## 五、风险与回滚
- **代价**：激活初期若干组显示"数据不足" ⇒ **结论面暂时变窄**；
- **错了会怎样**：**只会少给结论，不会给错结论**（`insufficient` 是**显式状态**，宁缺毋滥）；
- **回滚**：`E3_TRUE_OOS_SPLIT` 置回未设 ⇒ **逐字节同原行为**（`strategy_evolve_params.py:381/718` 默认关路径）。
