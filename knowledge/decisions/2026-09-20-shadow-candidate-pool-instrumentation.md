---
type: 决策（生产件 · 影子实验「候选池埋点」= 让影子可历史回放）
from: DSH
to: 全员
created: 2026-09-20
status: active
ref: 老大 2026-09-20 拍板「**丙**」（⑪ 采集侧落候选池埋点）· 件㉛ `AI-Suggestions/2026-09-20-影子离线预演-dsh.md`（证「影子榜不可历史重建」）· 决策件 `2026-09-19-refine-shadow-experiment.md` · 派单 `20260920-1110-dsh-claude-shadow-pool-instrumentation.md`
---

# 影子实验「候选池埋点」（⑪）—— 让影子**从上线日起**可历史回放

## 一、根因（亲验 `refine_shadow_service.py` 136 行全文）

| 件 | 现状 |
|---|---|
| `_market_ranks(date)` | 从 `kline_daily` **按需重算**全市场三因子秩（61 交易日回看）⇒ **这一半本来就可重算** |
| `shadow_pick()` | 用秩给**传入的 `refined` 列表**打分 ⇒ **只对候选池成员打分** |
| `record()` | 只落 `date / n_real / n_shadow / overlap / real_top10 / shadow_top10` ⇒ 🔴 **候选池本身一个字段没存** |

⇒ **不可回放的确切原因**：候选池 = live screener 当时吐出的 `refined` 列表（依赖**当时的**信号分与库内状态），
**无法由 `kline_daily` 事后重建**；而台账只留了两侧 top10 的代码 ⇒ 事后既无池、也无特征、也无信号分。
⇒ 件㉛ 的结论成立：**影子榜不可历史重建**。

## 二、规格（老大已批 ⑪）

### ① 落点（**硬**）
`G:\workagent1\shadow_pool\shadow_pool.db`（**单文件 SQLite**，append-only）。
**禁止**落 `stock-tool\data\`：亲验 `frontend/e2e/start_isolated_backend.ps1`（L198 起）在**起隔离栈前后**对
生产 `data/` 取快照并比对（新增 / **修改** / 删除**都拒**）⇒ 任何写入 `data/` 的埋点都会踩该断言。
（同族的 `refine_shadow_service` 硬边界原文即写了这条，现**亲验其实现**，出处落实。）

### ② 表结构（硬）
表 `pool`，主键 `(date, ts_code, source)`，**upsert 幂等**：

| 列 | 含义 |
|---|---|
| `date` / `ts_code` / `name` | 交易日 · 代码 · 名称 |
| `source` | 调用入口（8 个 screener / morning / tail）—— 供**分入口**回放 |
| `signal_score` / `refine_score` / `trend_level` | **live 侧不可重建的三个值**（本埋点的核心价值） |
| `r60` / `r20` / `amt20` | 当日三因子原值 |
| `r60_rank` / `r20_rank` / `amt_rank` | 当日**全市场**截面秩（0~1，与 `_market_ranks` 同口径） |
| `in_real_top` | 是否进了**真实榜**（0/1） |
| `written_at` | 写入刻 |

### ③ 行为边界（**继承影子实验的全部硬边界**）
- **绝不抛出**：任何异常只写 `_shadow.log`；**不得影响选股**（`refine_stocks` 返回对象一字不动）。
- **同日多入口 = union**：8 个 screener + morning + tail 各自 upsert，**不覆盖**他人行（主键含 `source`）。
- **幂等**：同一 `(date, ts_code, source)` 重复调用只更新、不新增行（`v1.8.27②`）。

### ④ 回放口径（**事前写死，影子期内不许改**）
`shadow_score = −r60_rank − r20_rank + amt_rank`（与决策件 §一 原式**逐字一致**）。
回放 = 从 `pool` 读某日（或区间）的池 + 秩 ⇒ **重算影子榜并与 `in_real_top` 对照** ⇒ **完全不依赖 live 服务**。

### ⑤ 体积与滚动
单文件 SQLite；**> 300MB 或满 24 个月** ⇒ 滚动归档（`v1.8.11`；归档**只移不删**，`v1.8.12②`）。

## 三、必须写在结论里的一句话（**别让老大误以为能追补历史**）

**本埋点只从「上线日起」可回放；已写入 `shadow_ledger.csv` 的历史行仍不可重建**（池子当时没留，事后无法造）。
⇒ 它**不改变**已发生的影子期判据效力，只让**今后**每一轮影子**变成可复算的**。
⇒ 副产品：将来任何**新口径**都可以用这张池子做**离线预演**（件㉛ 想做而做不到的那件事）。

## 四、边界

1. 本决策**不含**「全市场秩全量表」—— 池成员之外的秩不入库（二期，若将来口径需要再立）。
2. 埋点**不改**任何现有选股/排序逻辑；`refine_service.py` 的钩子调用不变。
3. 实施方 = Claude（生产服务代码）；DSH 负责验收（亲跑 + 阳性对照：造一条池记录 ⇒ 必须能回放出影子榜）。
