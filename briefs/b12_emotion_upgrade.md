# 任务 B12（Claude 执行）：情绪引擎升级——接入官方涨停池/炸板率/分层晋级率（P0-4）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只修改下列文件；不改 main.py / jobs.py / 路由。

## 背景
项目 `backend/app/services/emotion_service.py` 的 `calc_emotion()` 目前用 K 线推算涨停池计算情绪分数。项目已采集**官方东财涨停四池 + 同花顺涨停揭秘**（表：ZtPool/ZbPool/DtPool/YztPool/ThsLimitUp，在 `backend/app/models/zt_pool.py`，trade_date=YYYY-MM-DD）。战略评估结论：情绪引擎应改用官方数据（涨停/炸板/跌停/炸板率/分层晋级率），分数更准。

先 Read：`backend/app/services/emotion_service.py`（重点是 calc_emotion 的分数构成：赚钱效应40/连板高度25/晋级率20/涨跌家数15）、`backend/app/models/zt_pool.py`、`backend/app/models/emotion.py`（EmotionDaily 字段）、`backend/tests/test_emotion*.py`（若有）。

## 要做的事（向后兼容改造 calc_emotion）

### `backend/app/services/emotion_service.py`（修改）
1. 新增内部函数 `_official_pool_stats(db, trade_date) -> dict`：
   - 查当日 ZtPool 数（official_zt）、ZbPool 数（official_zb）、DtPool 数（official_dt）
   - 炸板率 break_rate = zb/(zt+zb)*100（均无 → None）
   - YztPool：promote_rate = (pct>=9.8 数)/总数*100（无 → None）
   - ZtPool 按 limit_days 分组 → 分层晋级率：今日 N 板 ∩ 昨日(N-1)板 / 昨日(N-1)板数（昨日 = ZtPool 前一交易日，与 market_struct_service.tier_promotion 逻辑一致——可先 Read `backend/app/services/market_struct_service.py` 的 tier_promotion 直接复用）
   - 返回 dict，全部字段缺失时返回空 dict（不抛异常）
2. `calc_emotion()` 结果 dict 增加键（**不改原有键与分数主结构**，纯增量）：
   - `official_zt_count` / `official_zb_count` / `official_dt_count` / `official_break_rate` / `official_promote_rate` / `official_tier_promotion`（来自 _official_pool_stats）
   - `emotion_score` 微调：**若 official_break_rate 存在**：>=40 减 8 分、>=30 减 5 分、<=15 加 3 分（上限钳制 0-100）；**若 official_promote_rate 存在**：>=50 加 4 分、<=10 减 4 分。不改变原有分数组成（赚钱效应40/高度25/晋级20/家数15）。
3. 加分调整要同步反映到 `emotion_phase` 判定（复用现有 `_emotion_phase(score, ...)`，只需传入调整后的 score）。
4. `save_emotion()` 不用改（EmotionDaily 没有新列也允许——**注意**：EmotionDaily 模型没有上述新字段，save_emotion 是 `EmotionDaily(**result)` 会因未知键报错！所以新增键不要传给 save_emotion——在 calc_emotion 返回值里带，但 save_emotion 调用处用白名单：修改 save_emotion，仅保存 EmotionDaily 已有字段（用 `{k:v for k,v in result.items() if hasattr(EmotionDaily, k) and k != 'trade_date'}`），其余键忽略。**注意这个改动要同时保留原有行为**（旧键仍存库）。

### `backend/tests/test_emotion_enhance.py`（新建）
- 纯函数测试 `_official_pool_stats` 的分层晋级率计算：构造 zt 行（limit_days）与昨日 zt 行 → 断言 N 板晋级率 dict（**直接复用 market_struct_service.tier_promotion 的行为**，用构造数据验证 emotion 的 _official_pool_stats 包装正确）
- 炸板率计算：zt=80 zb=20 → 20.0
- calc_emotion 分数微调（**不连库**）：直接测新增的分数调整逻辑——如果分数微调写成了纯函数 `_adjust_score(score, break_rate, promote_rate)`，请单独抽出来测（score=70+炸板率35 → 65；promote_rate 55 → +4 到 69；钳制 ≤100）。若没有抽成纯函数，请抽一个。
- save_emotion 白名单：构造 result 含未知键 → 不抛异常（DB 测试，monkeypatch 内存库建 EmotionDaily 表）

## 约束
- 不改动现有 calc_emotion 的返回键名与主分数构成；只增量。
- 不运行命令、不联网。

## 完成标准
回复一行总结：修改文件 + 新增 emotion 键数 + 测试函数数。不要运行命令。
