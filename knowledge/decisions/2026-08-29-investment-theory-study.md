---
date: 2026-08-29
tags: [投资理论, 行为金融, 仓位管理, 动量反转, 情绪周期, 止损盈亏比, 进化强化]
summary: 五主题投资理财炒股理论学习：行为金融（处置效应/锚定/过度自信/损失厌恶）、仓位管理（凯利/分数凯利/固定分数/波动率目标）、趋势动量（JT动量 vs A股反转）、情绪周期与游资生态、止损与盈亏比（R-multiple/ATR/移动止损）。每主题给出对本项目模块的映射与函数级落地建议（P0/P1/P2），文末 Top 5 立即可落地建议。
related: [evolution-philosophy, three-feature-positioning, two-level-arch, ultimate-evolution-deepening]
---

# 投资理财炒股理论专题研究（2026-08-29）

> 目标：把经典投资/交易理论翻译成 stock-tool 可落地的进化强化建议。
> 主线贯穿"少亏 > 选股"：所有建议优先服务"亏钱轻仓空仓、破位快止损、赚钱重仓"，其次才是提升选股胜率。
> 所有事实性结论附来源 URL；不确定或需回测验证的标注"待验证"。

---

## 主题一：行为金融 —— 处置效应 / 锚定 / 过度自信 / 损失厌恶

### 理论要点
- **前景理论（Kahneman & Tversky 1979）**：人对"得与失"的感受不对称——亏损的痛苦约为同等收益快乐的 **2~2.5 倍**（损失厌恶）；决策基于参照点（成本价）而非绝对财富；盈利时风险厌恶（落袋为安）、亏损时风险偏好（死扛翻本）。
- **处置效应**（Odean 1998）：倾向过早卖出盈利股、长期持有亏损股（"售盈持亏"）。心理账户 + 沉没成本谬误放大该效应。
- **锚定效应**：成本价 / 历史最高价成为决策锚点，忽略当前价值与趋势。
- **过度自信**（Barber & Odean）：高估自身判断 → 过度交易、持仓集中、忽视反向证据。交易频率与收益显著负相关。

### 实证依据
- 散户盈利股票平均持有 **17 天**、亏损股票 **102 天**；盈利止盈比例 82%、亏损止损比例仅 18%（Wind 统计）→ https://m.sohu.com/a/1000654721_122014422 、 https://m.toutiao.com/article/7627841490282906131/
- 上交所统计年鉴（2017）：自然人贡献 82.01% 交易量、仅获 9% 市场盈利；深交所+北大光华：83% 散户小幅盈利即减仓、67% 亏损时锚定成本死扛；交易最频繁前 20% 散户年化超额收益 **-8.03%** → https://xueqiu.com/9853476356/406146384
- 2026 ETF 客户投资行为洞察报告（中信/同花顺等）：浮亏 10%~20% 时仅约 35% 散户立即止损；浮亏 30%+ 才集中恐慌割肉 → https://www.toutiao.com/article/7677410500338287119
- 前景理论原理论述 → https://longportapp.cn/zh-CN/topics/37286089 ；https://caifuhao.eastmoney.com/news/1662724999
- 实证结论"止损策略收益优于买入持有"（处置效应、参考价格角度实证研究）→ https://www.lwinst.com/Liems/web/result/detail.htm?id=7b304f708051f45dd376c76b08bcbf85&index=cgk_journal&type=achievement

### 对本项目模块的映射
- **止损纪律**：`stop_loss_service.auto_create_stop_rules`（选股结果自动建"跌破止损价"预警，幂等防重）——已把"文字提示"升级为"自动预警"，直接对抗损失厌恶/处置效应。
- **仓位闸门**：`position_service.suggest_position`（半凯利 + 情绪调节：退潮×0.5、冰点×0、高潮×1.2 + 1% 铁律 + 单票30%上限）——已内置"亏钱轻仓空仓"的机械闸门。
- **过度自信防线**：`daily_brief_service.suggest_position`（情绪×环境）与交易频率监控缺失——暂无"过度交易"检测。
- **锚定对抗**：现有止损/止盈价由 `signals/price_levels.calc_price_levels`（支撑/压力/ATR）机械计算，天然不受成本价锚定影响——这是本项目已有优势。

### 可落地建议清单
| # | 建议 | 文件/函数 | 优先级 | 与"少亏>选股"契合点 |
|---|------|-----------|--------|---------------------|
| 1.1 | **止盈纪律化（对抗"过早卖出"）**：`stop_loss_service` 在现有跌破止损预警之外，增加"浮盈分级止盈/移动止损"预警规则（浮盈≥8% 后自动上移止损到保本；浮盈≥15% 后跟踪"最高价-3×ATR"）。避免用户赚 5% 就跑、坐电梯 | `stop_loss_service.py` 新增 `auto_create_take_profit_rules` / 或扩展 `_auto_create_stop_rules_locked` 的 params_json 增加 `trail_type` | **P0** | 让利润奔跑=少亏的镜像：赚了拿住，才不需要靠更多次交易补亏 |
| 1.2 | **每日复盘加"处置效应体检"**：`review_push_service` 复盘文本新增【行为体检】段——统计近30天"浮盈>8% 后最大回撤幅度"（是否过早卖）与"浮亏>5% 未止损天数"（是否死扛），推送提醒 | `review_push_service._daily_review_text` 或新增 `_behavior_check_text`（读 `strategy_evolution` 的 pct 序列） | **P1** | 直接提醒用户对抗处置效应，防止小亏拖成大亏 |
| 1.3 | **过度交易监控**：`strategy_monitor_service.monitor_strategy` 增加"周交易次数"统计，>N 次（如 10）提示"频率过高、注意过度自信"，供 daily_brief 引用 | `strategy_monitor_service.py` + `daily_brief_service.py` | **P1** | 少动=少错；频率与收益负相关是铁证 |
| 1.4 | **锚定反利用**：把"成本价锚"变成可执行规则——止损价一律按 `calc_price_levels` 的 ATR/结构位计算，禁止按成本价手动改（前端选股结果页提示"止损已由系统计算，勿以成本价修改"） | `signals/price_levels.py`（注释/文档）+ 前端提示文案 | P2 | 机械规则替代心理锚点 |

---

## 主题二：仓位管理 —— 凯利 / 分数凯利 / 固定分数 / 波动率目标

### 理论要点
- **凯利公式** f* = (b·p − q) / b（b=盈亏比 avg_win/avg_loss，p=胜率，q=1−p）：最大化长期对数增长率；f*≤0 表示负期望，不应下注。
- **分数凯利**：全凯利回撤可达 50%+、对胜率估计误差极敏感（胜率估计偏差 5% → 仓位偏差可达 20%+），实战普遍用 **半凯利（0.5×）**或 1/4 凯利：半凯利保留约 75% 增长率、回撤近似减半、参数容错大增。
- **固定分数法（2% 法则）**：单笔最大亏损 ≤ 总资金 2% → 仓位 = 可亏金额 ÷ 止损距离（止损越宽仓位越小），是凯利的简化稳健替代。
- **波动率目标（Volatility Targeting，Moreira & Muir 2017）**：仓位 ∝ 目标波动率/已实现波动率，波动大时降敞口、波动小时加敞口。A 股实证：对多数因子有效但改进有限，**下行波动率管理更优**；A 股因子波动率择时（波动大→降暴露）年化超额约 5%。

### 实证依据
- 凯利公式表（胜率×盈亏比 → 最优仓位；30% 胜率×1:1 为负=不交易）；2% 法则公式 → https://m.toutiao.com/article/7631024477387637248/
- 半凯利 vs 全凯利 vs 1/4 凯利（增长率/回撤/容错对比；AQR 研究：胜率估计不确定性>10% 时半凯利更优）→ https://m8.com.cn/article/risk-management-kelly-101 、 https://caifuhao.eastmoney.com/news/20260813183725848339050 、 https://xueqiu.com/1411852230/391944003
- 连续版本凯利 f*=μ/σ²、分数凯利模拟（全凯利平均最大回撤 60.3% vs 半凯利 34.5% vs 固定30% 20.9%）→ https://coriva.eu.org/kelly-criterion-position-sizing/ 、 https://longbridge.com/zh-CN/learn/kelly-criterion-100679
- 波动率管理策略在 A 股：对 FF 五因子改进效果有限（小市值高波动压制）→ https://search.napstic.cn/literature/degree/0620200800113432 ；下行波动率管理优于普通波动率管理 → https://search.napstic.cn/literature/degree/0620240900213490 ；因子波动率择时年化超额约 5% → https://newetds.lib.tsinghua.edu.cn/qh/paper/summary?dbCode=ETDQH&sysId=254562 ；目标波动率组合夏普>1.8 → https://www.fxbaogao.com/detail/4086030
- A 股 T+1 与差异化涨跌幅（主板10%/创业板科创板20%/北交所30%）生态约束：20% 板首板炸板率 60%+、次日溢价仅 3.2% → https://www.donews.com/news/detail/4/5955504.html 、 https://www.stcn.com/article/detail/3216636.html

### 对本项目模块的映射
- `position_service.kelly_fraction` + `suggest_position`：已实现半凯利（HALF_KELLY=0.5）、1% 铁律、单票30%上限、情绪调节（冰点空仓/退潮减半）。**已是本项目最贴近理论的模块**。
- 缺口：① 无波动率目标调节（未用个股/指数波动率缩放仓位）；② 无 T+1/涨跌停约束（跌停卖不出、一字板买不进未建模）；③ 无样本置信度分级（samples≥5 即用，未按样本量打折）；④ 无连亏缩减（资金曲线反馈）。
- `tail_service` 已把 `suggest_position` 接到尾盘宝输出（stats.win_3d/avg_win_3d/avg_loss_3d + emotion）——数据链已通。

### 可落地建议清单
| # | 建议 | 文件/函数 | 优先级 | 与"少亏>选股"契合点 |
|---|------|-----------|--------|---------------------|
| 2.1 | **波动率目标乘数**：`suggest_position` 增加 `realized_vol` 参数，position = base × min(1.0, target_vol / max(realized_vol, target_vol))；target_vol 取 20 日指数波动率基准（如 2% 日波动）或全市场中位数。数据源：`screener_service.eval_condition` 已有 `volatility_low`（20日std）可复用，指数波动用 `market_environment_service` 的上证序列自算 | `position_service.py:suggest_position` | **P0** | 波动大自动降仓=亏损期自动轻仓，直接落实"亏钱轻仓" |
| 2.2 | **T+1/涨跌停约束**：`suggest_position` 或 `stop_loss_service` 增加约束检查——① 目标价接近涨停（±0.5%）时提示"可能买不进，降档或放弃"；② 持仓触发止损但当日跌停时标记"无法卖出，次日优先处理+风险提示"。涨跌停判断复用 `emotion_service._detect_limit_up` 逻辑 | `position_service.py` / `stop_loss_service.py` | **P0** | 跌停卖不出是 A 股特有的"亏钱放大"点，必须显式建模 |
| 2.3 | **连亏缩减（资金曲线反馈）**：`suggest_position` 增加 `recent_loss_streak` 参数，连亏≥3 笔仓位×0.5、连亏≥5 笔×0.2 或建议空仓（对齐游资"单日总回撤超5%强制空仓3天"纪律）。数据来源：`strategy_evolution` 按时间倒序统计该策略最近 N 笔 pct 符号 | `position_service.py:suggest_position` | P1 | 亏损期强制缩量，防止"越亏越赌"的翻本心理 |
| 2.4 | **样本置信度分级**：samples<10 仓位×0.5；10~20 ×0.75；≥20 全量（与进化淘汰样本门槛 20 对齐）。当前 `samples < 5` 直接给默认 15% 过粗 | `position_service.py:suggest_position` | P1 | 样本不足=参数不可信=轻仓，宁缺毋滥的仓位版 |
| 2.5 | **凯利输入质量**：`tail_service` 传的 avg_win_3d/avg_loss_3d 若为 0 或 None 时按默认处理并注明"用默认仓位"，避免 0/0 脏数据算出极端仓位（防御性校验） | `tail_service.py` 第 616-626 行 / `position_service.kelly_fraction` | P2 | 参数估计错误 → 仓位错误 → 亏钱；宁保守勿激进 |

---

## 主题三：趋势与动量 —— JT 动量 vs A 股反转

### 理论要点
- **Jegadeesh & Titman (1993)**：买入过去 3~12 个月赢家、卖出输家，持有 3~12 个月有显著超额（美股/成熟市场）；动量来自信息反应不足 + 羊群行为。
- **A 股特殊性**：**短期反转为主、中期动量弱**。周度/月度层面反转效应显著（1-4 周最强，10~20 日反转 IC 最高，60 日衰减）；**高换手股反转、低换手股才有动量**；行业/板块层面动量比个股强；下跌+低波动环境下动量因子更有效，上涨+高波动环境下反转更有效（环境分域）。
- **12-1 月动量**（剔除最近 1 个月）是成熟做法：规避短期反转污染近月收益。

### 实证依据
- Li, Qiu & Wu (2010, 1994-2007 中国)：25 种动量策略无显著动量利润，短期反转显著（1-3 月形成/持有期，反转策略年均约 12%）→ https://www.econbiz.de/Record/momentum-and-seasonality-in-chinese-stock-markets-bin/10009483361
- PLOS ONE (2015, 1997-2012 沪深)：短期/中长期反转效应均存在，熊市阶段短期反转更显著 → https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0137892&type=printable
- 动量因子综述：Ret240_20（一年动量剔除20日）A 股 RankIC 均值 **-0.46%**（无稳定动量）；行业动量（MOM_1Y 按中信行业）显著为正；环境分域：下跌+低波动→动量强，上涨+高波动→反转强 → https://xueqiu.com/5537510351/264906792
- 反转因子实证：西部金工短期反转 IC 0.041、年化 ICIR 1.213；"反转+最高单日收益"复合因子 IC 0.047、ICIR 1.408 → https://m.toutiao.com/article/7639206316153569827 ；国盛 New_Ret20 月度 IC -0.057、ICIR -2.60 → https://baike.baidu.com/item/%E5%8F%8D%E8%BD%AC%E6%95%88%E5%BA%94
- 反转窗口强度：5日 IC 0.042 / 10日 0.051 / 20日 0.038 / 60日 0.012（衰减）→ https://wayz11.blog.csdn.net/article/details/159885881
- 周度反转显著、低换手股有动量、高换手股反转（2010 后沪深创）→ https://www.sciencedirect.com/science/article/abs/pii/S1059056018301928
- 新能源板块实证：5 日反转策略年化 18.7% > 20 日动量 12.3%（政策事件过度反应窗口）→ https://www.researchgate.net/publication/398875556

### 对本项目模块的映射
- `screener_service.eval_condition`：`momentum_12m`（12月动量>0，**未剔除近1月**——直接用 `klines[-251]` 到 `klines[-1]` 全程收益）、`volatility_low`（20日std<3.5）、`trend_strength`（60日涨幅>15%）。
- `momentum_mid` 策略条件 = [momentum_12m, ma_bullish, volatility_low]（中期动量+趋势+低波）。
- `breakout`（突破60日新高）本质是"短期动量/创新高"因子（欧奈尔 N/S 同源）；`trend_follow` 是均线趋势（中期动量近似）。
- 进化闭环（`strategy_evolve_params` 网格搜索 + `refine_skills` 环境×策略胜率）已天然支持"参数/环境分域调优"，但**因子本身口径未按 A 股反转实证校准**。

### 可落地建议清单
| # | 建议 | 文件/函数 | 优先级 | 与"少亏>选股"契合点 |
|---|------|-----------|--------|---------------------|
| 3.1 | **momentum_12m 改为 12-1 月动量（剔除近 20 交易日）**：`klines[-idx-21]` 为基准 vs 20 日前收盘，即用 `[T-250, T-20]` 区间收益代替 `[T-251, T]` 全程收益，规避 1 个月短期反转污染。阈值可从 >0 提升为 >10%（待回测，纳入 `strategy_evolve_params` 参数网格） | `screener_service.py` `eval_condition` 的 `momentum_12m` 分支（389-396行） | **P0** | 动量口径修正=少买"追高后反转"的票，避免接盘短期反转 |
| 3.2 | **新增"短期反转"因子用于 bottom_reversal/oversold_bounce**：`reversal_5d`（近5日涨幅<-8% 且 未创新低+放量企稳）作为底部反转策略的增强条件（A股 5-20 日反转 IC 0.04-0.05 实证） | `screener_service.py` 新增 `eval_condition` 分支 + `bottom_reversal` 策略条件追加 | **P1** | 反转=在恐慌低点买，天然符合"低吸少追高" |
| 3.3 | **高换手过滤**：`momentum_mid` 条件追加 `turnover_ok`（20日均换手率<8%，高换手股动量失效而反转强）；换手率数据源 `stock_zh_a_spot_em` 或腾讯快照 | `screener_service.py` 新条件 + `momentum_mid`/`trend_follow` 策略条件 | **P1** | 过滤高换手=过滤过热追高盘，降低回撤 |
| 3.4 | **行业动量因子（复用概念板块数据）**：`concept_board` 已有全市场概念板块当日涨幅，可计算"板块 20 日涨幅"并给成分股加分（行业动量显著为正的实证） | `screener_service.py` / `factor_service.py` 新增 `industry_momentum_20d`，接入 `industry` 选股排序 | P2 | 顺板块趋势选股=提高胜率（选股端增强，不改仓位纪律） |
| 3.5 | **环境分域校验动量**：在 `refine_skills`/`run_evolution_round` 按环境（牛/熊/震荡）分组统计 momentum_mid 胜率，验证"下跌+低波动时动量更有效"在项目数据中是否成立（样本≥20 才下结论，宁缺毋滥） | `evolution_service.py`（现有环境分组机制，仅加统计维度） | P2 | 环境适配=顺势而为，避免逆环境硬做 |

---

## 主题四：情绪周期与游资生态

### 理论要点
- **情绪周期五阶段**：冰点 → 启动/发酵 → 主升/高潮 → 分歧 → 退潮（再回冰点），一轮完整周期约 **16~31 天**。核心指标：**连板高度、涨停/跌停家数、炸板率、连板晋级率、昨日涨停溢价（赚钱效应）**。
- **阶段量化阈值**（游资共识）：冰点=涨停<20-30 家、连板高度≤3 板、炸板率>40-50%、晋级率<20-25%、昨日涨停溢价转负；主升=涨停 50-80+、高度 6 板+、炸板率<20-30%、晋级率>50%、溢价>3%；退潮=高度断板回落、涨停骤减、跌停回升、炸板率>40%。
- **龙头战法胜率真相**：胜率不高但盈亏比极高——成熟短线手胜率 30~50%、盈亏比 1:3~1:5 即可稳定盈利；顶级游资（陈小群 3416 笔实盘）胜率 45~48%、盈亏比约 6:1，靠"小亏大赚"而非高胜率。
- **板位晋级数据**：首板晋级二板仅 10~18%；二板定龙（一进二）次日盈利概率 50~72%；首板低开/反向首板长期亏损；连板龙头（3 板+）胜率约 49%、盈亏比 1.5 最优。

### 实证依据
- 情绪周期五阶段量化判定体系（连板高度/涨停家数/炸板率/昨日涨停溢价/大面数量 + 辅助晋级率）→ https://www.toutiao.com/article/7651410899713966619/ 、 https://m.tgb.cn/a/2rcC5oTBgTB
- 情绪周期 16-31 天一轮 + 昨日涨停表现指数（同花顺 883900）→ https://www.toutiao.com/article/7599216021127397928/
- 五阶段指标表（连板高度/涨停跌停比/炸板率/晋级率/昨日涨停平均涨幅 分阶段阈值）→ https://vcai.cn/index.php/celue-ticaitouji-3
- 六阶段周期与仓位映射（冰点仓位0、试错≤2成、主升3-5成、退潮清仓）→ https://xueqiu.com/7472946702/385798827
- 五合一策略 8 年回测：连板龙头胜率 49.4%/盈亏比 1.5；一进二 41%；首板低开 33.6% 亏损；反向首板低开 33.1% 亏损 → https://www.joinquant.com/view/community/detail/0075dffa82139094fcec6b25f57b9d13
- 龙头战法胜率结构（新手 10-20% / 成熟 30-50% / 顶级 50-60%，靠盈亏比 1:3~1:5）→ https://m.tgb.cn/a/2qm4N2cgK4L
- 陈小群 45-48% 胜率、6:1 盈亏比、单票浮亏 3% 无条件割肉、单日回撤超 5% 强制空仓 3 天 → https://www.toutiao.com/a1867235746656328 、 https://www.toutiao.com/article/7654056967958233606
- 首板晋级二板 10-18%、二板定龙 50-72% → https://www.toutiao.com/w/1871333460354048/ 、 https://9fzt.com/common/4fca635701c0ffc11afbfea4dcb59bb9.html
- 头部游资席位打板成功率仅 42-44%（Choice 统计，跟风游资无参考价值）→ https://www.donews.com/news/detail/4/5955504.html

### 对本项目模块的映射
- `emotion_service`：`calc_emotion` → `_emotion_phase`（高潮≥75/回暖≥55/震荡≥35/退潮/冰点 + **硬性降档**：跌停≥50 或涨跌比<0.2 直接冰点——已对齐"极端恐慌优先"）；`_official_pool_stats`（官方四池炸板率/晋级率/分层晋级率）、`_calc_promotion_rate`（昨日涨停今日晋级比例）、`_adjust_score`（炸板率/晋级率微调 ±8/±4）——**情绪周期体系已相当完整**。
- `zt_service.calc_sentiment`：打板情绪速算（涨停/炸板/跌停 + 炸板率 + 连板高度 + 梯队 + 晋级率）。
- `morning_service._auction_signal` / `_auction_trend`：市场级竞价信号（高开/低开/涨停/跌停家数、平均量比、主力净流入）→ 当天趋势研判（bull/bear/flat），已接入总策略环境（D6⑭）。
- `position_service.suggest_position` 情绪调节已存在（冰点×0、退潮×0.5）→ 但**未随情绪周期自动空仓/降档到早盘宝选股环节**（早盘宝仍会选股并推送）。
- `microdragon_service`（微龙战法）/`dragon_pick`：独立战法，不参与终极进化（2026-08-28 决策）。

### 可落地建议清单
| # | 建议 | 文件/函数 | 优先级 | 与"少亏>选股"契合点 |
|---|------|-----------|--------|---------------------|
| 4.1 | **早盘宝情绪闸门（周期空仓）**：`morning_service.run_morning_screen` 在选股前读 `calc_emotion()` 的 emotion_phase——冰点/退潮时返回"情绪退潮/冰点，今日不选股"（空结果+推送提醒），或对结果整体降档（建议分级降为"观察"）。对齐"退潮期任何模式胜率<30%，唯一正确操作是空仓" | `morning_service.py:run_morning_screen`（非交易日守卫之后） | **P0** | 直接落实"亏钱空仓"——退潮期不出手就是最大止损 |
| 4.2 | **昨日涨停溢价指数化**：`emotion_service` 已有 `_calc_prev_limit_up_performance`（昨日涨停股今日平均涨幅），建议暴露为 `prev_limit_up_avg` 字段并加入分数合成（对标同花顺 883900 昨日涨停表现，跌>2% 赚钱效应崩塌、转正>1% 回暖信号） | `emotion_service.py:calc_emotion` 输出 + `_adjust_score` 增量微调 | **P1** | 赚钱效应是情绪温度计核心，直接决定该不该出手 |
| 4.3 | **情绪周期 × 策略胜率分组进化**：`refine_skills`/`run_evolution_round` 已按 环境×策略 分组，增加 **emotion_phase × 策略** 分组统计（strategy_evolution 已存 emotion_phase 字段！），验证"发酵/主升期早盘宝胜率显著高于退潮期"并据此分环境下发权重 | `evolution_service.py`（复用现有分组机制，加 emotion_phase 维度） | **P1** | 让进化自动学会"情绪好才重仓做、情绪差自动降权" |
| 4.4 | **连板梯队/晋级率接入早盘宝竞价信号**：`_auction_signal` 目前只统计竞价涨跌停家数；建议读取昨日 `zt_pool` 数据补充"昨日连板今日竞价表现"（昨日涨停今日高开比例），强化当天趋势研判的赚钱效应维度 | `morning_service.py:_auction_signal` + `zt_service.calc_sentiment` 复用 | P1 | 竞价+隔日溢价双确认，减少"高开诱多"误判 |
| 4.5 | **微龙战法胜率预期校准**：把"二板定龙 50-72% / 首板 10-18% / 连板龙头盈亏比 1.5"作为微龙战法（`microdragon_service`）的选股门槛参考（如只做"一进二/二板定龙"形态、过滤首板低开形态），并在复盘展示实际胜率 vs 该基准 | `microdragon_service.py` + `review_push_service` | P2 | 用实证胜率基准约束独立战法，避免无数据自信 |

---

## 主题五：止损与盈亏比 —— R-multiple / ATR / 移动止损

### 理论要点
- **R-multiple（Van Tharp）**：1R = 单笔初始风险（入场价−初始止损价）；每笔结果记为 R 的倍数（+2R/-1R…）。**期望值 E(R) = 胜率×平均盈利R − 败率×1R**——唯一同时度量胜率与赔率的指标；负期望的策略任何仓位管理都救不活。
- **关键结论**：70% 胜率但平均赢 0.8R/亏 1.5R = 负期望（−0.09R/笔）；40% 胜率但赢 2.5R = +0.40R/笔（大赚）。**盈亏比通常比胜率更容易提升、更稳健**。
- **ATR 止损**：止损价 = 入场价 − N×ATR(14)；倍数按波动/周期分档——短线 1.5×、波段 2×、长线 3×（低波动股 1.5×、高波动 2.5-3×）。
- **移动止损（吊灯止损 Chandelier Exit）**：止损 = 期间最高价 − 3×ATR(22)，只上移不下移；盈利≥1R 后才激活移动（先保本再跟踪）——"截断亏损、让利润奔跑"的机械实现。
- A 股实务：固定 3-5% 止损被正常波动洗出率 71%，ATR 动态止损仅 28%；移动止损能显著改善"坐电梯"。

### 实证依据
- R-multiple 期望公式 + 70%胜率负期望 vs 40%胜率正期望对照表 → https://completetradersedge.com?p=227365/ 、 https://www.tradevia.app/blogs/trading-expectancy-r-multiples/ 、 https://liquidityscan.io/blog/risk-to-reward-vs-win-rate-which-matters-more-for-profitability
- E(R) 分档（0.1~0.3R/笔即为良好边缘；趋势跟随典型 30-40% 胜率 +3R/−1R，期望 0.2~0.5R）→ https://www.huihezuo.com/news-detail.php?id=art_term_expectancy_2026r
- ATR 止损倍数分档（1.5x 短线/2x 波段/3x 长线）+ 吊灯止损公式 HH(22)−3×ATR(22) → https://volatilitybox.com/research/volatility-adjusted-stop-losses 、 https://tradersagency.com/blog/stop-loss-strategy-protect-trading-capital
- ATR 动态止损与固定止损对比（被洗出 15% vs 72%；ATR 动态止损保护利润 +31%）→ https://www.tdxzb.com/?id=11495 ；固定 3-5% 止损被洗 71% vs ATR 28% → https://m.toutiao.com/article/7580899894202860032
- 移动止损激活时机（盈利≥1R 后上移至保本）→ https://www.tradewink.com/learn/trailing-stop-complete-guide ；ATR 分波动档设置（低波1.5/中波2/高波2.5-3倍）→ https://k.sina.com.cn/article_7879922977_1d5ae152101901bd72.html

### 对本项目模块的映射
- `signals/price_levels.calc_price_levels`：止损 = entry_lo − 2×ATR(14)（固定 2 倍，未按周期/波动分档）；盈亏比 ratio = (t1−entry_lo)/(entry_lo−stop)，<1.5 降级提示（已实现！）。但**无 R 记录落库、无移动止损**。
- `stop_loss_service.auto_create_stop_rules`：把 stop 价转成跌破预警（幂等、进程锁）——**"破位快止损"的提醒侧已闭环**；但触发后无 R 记录、无移动止损升级。
- `strategy_evolution`：有 pct_1d/3d/5d、win_3d/hit_3d、max_5d——**无 entry/stop/R 字段**，进化评估只看胜率/达标率，未看期望 R 值（`refine_skills` 用 3日胜率≥45% 判稳定）。
- `master_strategy_service` 权重进化（强化1.3/稳定1.0/观察0.8/淘汰0.3）与 `strategy_monitor_service` 疑似失效监控——评估维度 = 胜率为主。

### 可落地建议清单
| # | 建议 | 文件/函数 | 优先级 | 与"少亏>选股"契合点 |
|---|------|-----------|--------|---------------------|
| 5.1 | **止损价按周期/波动分档**：`calc_price_levels` 增加 `horizon` 参数（short=1.5×ATR / mid=2×ATR / long=3×ATR），波动率异常高（20日std>5%）时自动放宽一档，防止正常波动洗损。调用方 `signal_service`/`morning_service` 传入 horizon | `signals/price_levels.py:calc_price_levels` | **P0** | 止损太紧=被洗出后追高再亏；止损宽度匹配波动=少亏更稳 |
| 5.2 | **R 记录落库 + 期望值进化评估**：`strategy_evolution` 增加 `entry_price`/`stop_price`（或 `risk_pct`），`backfill_evolution` 回填时同时算 `r_1d = pct_1d/risk_pct`；`refine_skills` 评估从"3日胜率"升级为"**期望R值 E(R)=胜率×avg_win_R − 败率×1R ≥ 0.15** 判强化"（E(R)<0 直接观察/降权） | `models/evolution.py` + `evolution_service.py:refine_skills`（502-547行） | **P0** | 胜率会骗人、期望R不会——用 E(R) 判断策略真伪，进化更准 |
| 5.3 | **移动止损预警（破位快止损+利润保护）**：`stop_loss_service` 支持"浮动止损"规则——初始止损预警触发后不删，而是按持有期间最高价生成"最高价−3×ATR"的新预警（只上移不下移，对齐吊灯止损）；同时推送文案注明"破位快止损" | `stop_loss_service.py`（params_json 增加 `trail_type:"chandelier"` + 预警扫描逻辑） | **P0** | 既防深套（初始止损）又防坐电梯（移动止损），两端都少亏 |
| 5.4 | **尾盘宝仓位建议接入 ATR 风险预算**：`tail_service` 调用 `suggest_position` 时传入 `stop_distance_pct`（尾盘 stop 价与现价的百分比距离），用"2% 铁律 → 仓位 = 2%/stop_distance"做交叉约束（固定分数法），与半凯利取 min | `tail_service.py` 616-626行 + `position_service.py:suggest_position` 新增 `stop_distance_pct` 参数 | P1 | 止损越宽仓位越小——波动与仓位联动，单笔亏损封顶 |
| 5.5 | **复盘展示期望值仪表盘**：`review_push_service` 复盘新增【期望值】段——每策略展示 胜率/平均盈利R/平均亏损R/E(R)/盈亏比，对照"E(R)≥0.15 为合格"基准；`strategy_monitor_service` 的 fail 判定增加 E(R)<0 维度 | `review_push_service.py` + `strategy_monitor_service.py:monitor_strategy` | P1 | 用 E(R) 说话=少被高胜率假象误导，进化方向更准 |

---

## Top 5 立即可落地建议（排序）

> 排序原则：投入小 × 与"少亏>选股"契合度最高 × 数据/代码链路已通。

1. **【P0 · 主题五】R 记录落库 + 期望值进化评估**（`models/evolution.py` + `evolution_service.refine_skills`）
   给 strategy_evolution 补 entry/stop → 回填 r_1d → refine_skills 用 **E(R)≥0.15 判强化** 替代纯胜率口径。这是把"胜率会骗人"变成项目事实的最短路径，直接提升进化闭环质量（关联"进化增强而非放弃"——E(R) 为策略进化提供更可信的增强方向）。

2. **【P0 · 主题四】早盘宝情绪闸门**（`morning_service.run_morning_screen`）
   冰点/退潮 → 今日不选股（空结果+提醒）。一天成本，直接把"退潮期胜率<30%、空仓即最大止损"的游资共识落成代码——最纯粹的一条"少亏"。

3. **【P0 · 主题二】波动率目标乘数 + T+1/涨跌停约束**（`position_service.suggest_position`）
   仓位 × min(1, target_vol/realized_vol)，并检查"涨停买不进/跌停卖不出"。波动大自动轻仓 + A 股特有流动性约束显式化，两条都是"亏钱轻仓空仓"的机械保证。

4. **【P0 · 主题三】momentum_12m 改 12-1 月动量**（`screener_service.eval_condition`）
   剔除近 20 交易日再算动量，规避 A 股 1 个月短期反转污染（RankIC -0.46% 的教训）。一行改动，直接修正 momentum_mid/趋势策略的选股口径，参数进化网格顺带生效。

5. **【P0 · 主题五】止损分档 + 移动止损预警**（`signals/price_levels.calc_price_levels` + `stop_loss_service`）
   止损倍数按 horizon/波动率分档（1.5/2/3×ATR），预警支持"最高价−3×ATR"吊灯式上移。既防被正常波动洗损，又防利润坐电梯——"破位快止损、让利润奔跑"双端闭环。

> 说明：以上 5 项均为 P0，彼此独立可单独实施；P1/P2 建议见各主题表格，可排入后续进化批次（建议登记 `knowledge/schedule.md` + `jobs._DUE_ITEMS` 以便 due_reminder 提醒）。所有阈值（E(R)≥0.15、换手率<8%、连亏3笔×0.5 等）均为文献推荐起点，需用 `strategy_evolve_params` 或人工回测在项目数据上验证后固化（"待验证"标注处同理）。
