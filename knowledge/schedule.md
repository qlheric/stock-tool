# stock-tool 排期/待办清单（延时工作 + 定时工作）

> 本文档是**所有延时工作（有截止日的部署/实现任务）与定时工作（每日 cron 任务）的唯一权威记录**。
> 更新规则：新增/完成一项 → 更新本文档（状态/完成日期）；到期提醒由 `job_due_reminder`（每日 cron）读取本文档"延时工作"的 due_date，当天准点推送微信。
> 记录位置：`G:\workagent1\stock-tool\knowledge\schedule.md`（本文档）。

---

## 一、延时工作（有截止日，到期提醒）

| 项   | 内容                                                                                                                          | 状态                                                                                | 到期日(due_date) | 提醒时间  | 备注                                                                                                                                                                                                                          |
| --- | --------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ------------- | ----- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | **两级进化架构实现**（b18 Phase 0-5：统一口径→中枢L1→选股→技能→参数L2）                                                                            | **Phase 0-3 + Phase 5 done**；**Phase 4 按板块回放 pending（数据门槛）**                      | 2026-09-07    | 09:15 | ✅ Phase 5 全量 pytest 342 全过（8-29 隔离测试库）；**Phase 4 按板块回放**：8-29 实测 182 回填记录最大板块组仅 5 样本，按"宁缺毋滥"维持 pending，**自动激活阈值 = 某 (板块×策略) 回填样本 ≥30**（每轮进化后自检）。**8-31 WorkBuddy 发现逾期提醒盲区 → due_date 顺延至 9-07 检查点 + due_reminder 已加逾期兜底分支** |
| D2  | **双核口径统一**（refine_skills pct_3d vs run_evolution_round pct_1d 判定不一致）                                                        | **done**                                                                          | 2026-08-28    | 20:30 | ✅ 核实两侧均用 trading_style.eval_window 周期匹配+同阈值，口径已一致，无需改码                                                                                                                                                                      |
| D3  | **run_industry_screener 补权重读取**（现在完全不读进化权重）                                                                                 | **done**（8-29）                                                                    | 2026-08-29    | 09:15 | ✅ 按 run_screener 同范式补 get_strategy_weight(env,"industry",board=行业名) 加权，失败降级不阻断                                                                                                                                              |
| D4  | **核验今晚进化后 morning 状态**（是否从淘汰0.3回到正常）                                                                                        | **done**                                                                          | 2026-08-27    | 09:20 | ✅ morning 整体层已标注"独立/1.0"（2026-08-28），不再有"淘汰0.3"误判；evolution_check 继续每日自动核验                                                                                                                                                  |
| D5  | **8-26 K线补拉完成后，重新生成8-26复盘缓存**（generate_report('2026-08-26')，K线完整避免卡死）                                                       | **done**                                                                          | 2026-08-27    | 补拉后   | ✅ 8-26 K线补全5545条，复盘缓存已生成(daily_2026-08-26.json, 9757B), 已推送微信                                                                                                                                                               |
| D6  | **三功能深度部分**（8-28 随两级架构一起）：①尾盘宝板块/维度独立进化(tail_dim+板块权重) ②终极策略建仓真实胜率验证闭环 ③早盘宝 auction_trend 接入总策略环境(market_environment 竞价子环境) | **①②③ 全部 done**（①8-29）                                                            | 2026-08-29    | 09:15 | ✅ ③竞价子环境（8-28）；✅ ②建仓真实胜率验证闭环（8-28，见 decisions/2026-08-28-ultimate-evolution-deepening.md）；✅ ①tail_dim 维度进化上线（8-29：TAIL_FACTOR_GROUPS 11 维度 + tail_pick.factors 加列迁移 + 中枢拆组 + _apply_tail_dim_weights + test_tail_dim.py）    |
| D7  | **watchdog 调度器活性检查**（防 8-28 调度器静默停摆重演；方案B：心跳先写 alive 标记再跑长任务，watchdog 检查标记新鲜度）                                              | **done**（8-29）                                                                    | 2026-08-29    | 09:15 | ✅ 心跳写 scheduler_alive.txt + 启动也写（main.py lifespan）；watchdog 标记过期15分钟→杀uvicorn重启+30分钟冷却。**两次实战验证**（17:18 部署触发 + 18:38 部署重启）                                                                                                  |
| D8  | **投资理论落地批次（学习闭环 P0×5）**：①早盘宝情绪闸门（冰点/退潮不选股）②momentum_12m 改 12-1 月动量 ③波动率目标乘数+T+1/涨跌停约束 ④止损 ATR 分档+移动止损 ⑤R 记录落库+E(R) 期望值进化评估  | **①②③④⑤ 全部 done**（8-30 实现，回归通过后部署）                                                | 2026-08-31    | 09:15 | 依据 decisions/2026-08-29-investment-theory-study.md；②8-29 上线；①③④⑤ 8-30 实现（情绪闸门+前端展示/波动率目标+T1约束/ATR分档1.5-3×+吊灯移动止损/R列迁移+E(R)负期望强制观察）；新增 18 个测试；全量回归后随 D9 一起部署                                                                 |
| D9  | **Tushare 接入**（用户 8-29 注册免费档）：适配器+日历兜底+每日交叉校验                                                                               | **done**（✅ 全部完成：8-31 21:42 部署上线；**9-01 21:05 首跑通过**——新股校验"本地无缺失"+估值对账通过，DSH 复核闭环） | 2026-08-31    | 09:15 | 见 decisions/2026-08-30-tushare-integration.md：**免费档全接口 1次/小时**，只能每日校验级调用；2000分=200元/年已购（9-01），限频已放宽                                                                                                                         |
| D10 | **外部大脑（Obsidian）共享配置**：Claude Code + 豆包 + WorkBuddy 接入 `G:/Obsidian/AI_Project_Memory`                                      | **done（8-30 DSH 验收通过）**                                                           | 2026-08-31    | 09:15 | ✅ ①REST API https://127.0.0.1:27124（HTTPS 自签+Bearer，authenticated=True）②AGENTS.md ✓ ③~/.claude.json mcpServers=obsidian ✓ ④Claude 实测检索"早盘宝"18 条并定位踩坑记录 ✓ ⑤三 AI config.md 协作规范 ✓。用户 8-30 完成全部连接                              |
| E1  | **进化理想·阶段0 基建**：Phase4 历史回放引擎（降门槛+分账记账）+ 回测框架 v1（样本外切分）+ 三线达标线写死；Tushare 充值接线                                               | pending（9-07 批次部署后 done）                                                          | 2026-09-07    | 09:15 | 见 decisions/2026-09-01-evolution-ideal-plan.md（六问定稿）；**Claude 任务12 ✅ 9-01 已交付验收（commit 4a8ab02，382/382 回归全过）**；豆包任务3 ✅（设计稿+高保真原型双验收）；WorkBuddy 任务5 ✅（里程碑清单已审）；老大充值 ✅（9-01）。剩余：DSH 三线达标线写死（9-07 前）+ 财务因子接线=任务13（9-08）        |
| E2  | **阶段1 跑量**：回放 8-17 起全历史→回放样本库（分账）；Tushare 财务因子接线+基本面因子完整化；进化加显著性门槛                                                          | pending                                                                           | 2026-09-21    | 09:15 | 同 decisions/2026-09-01-evolution-ideal-plan.md                                                                                                                                                                              |
| E3  | **阶段2 提速**：回放样本喂进化，三线逼近达标线；三线仪表盘+进化引导 UI 上线；模拟盘启动（样本外回测达标=准入）                                                               | pending                                                                           | 2026-10-12    | 09:15 | 同 decisions                                                                                                                                                                                                                 |
| E4  | **阶段3 模拟验证**：模拟盘 1-2 月；每线达标→升小资金实盘；实盘导入通道开发（老大上传实盘数据）                                                                       | pending                                                                           | 2026-11-02    | 09:15 | 同 decisions                                                                                                                                                                                                                 |
| E5  | **阶段4 实盘+ML**：小资金实盘 3 个月；LightGBM 排序模型；Q1 系统级目标整体验收（年度60%及格/80%达标）                                                          | pending                                                                           | 2026-12-01    | 09:15 | 同 decisions                                                                                                                                                                                                                 |
| E6  | **前端关键路径 E2E 基建**（webapp-testing/Playwright 落地：主页/早盘宝/尾盘宝/选股器/进化理想 5 条冒烟路径）                                                 | pending                                                                           | 2026-09-21    | 09:15 | 见 decisions/2026-09-01-team-skills-audit.md；Claude 任务 14（阶段1 并行）                                                                                                                                                            |
| E7  | **退潮日尾盘宝收紧**（统一情绪强度计：五阶段+1进2晋级率+NH-NL+跌停家数合成 0-100；尾盘宝三档收紧 40/25/15；早盘宝接入同一强度计）                              | pending                                                                           | 2026-09-14    | 09:15 | 9-03 复盘老大拍板（退潮32分早盘宝0只/尾盘宝10只不对称）；Claude 任务17；口径见 03-Knowledge/How-To/vibe情绪周期进阶指标.md                                                                                                                                   |

> 定时提醒机制：`job_due_reminder`（每日 09:15，早盘宝前）读取上表 due_date 为"今天"且状态 pending 的项，推送到微信提醒。到期需人工介入的项标记 done 后不再提醒。

---

## 二、定时工作（每日 cron，自动执行）

> 权威来源见 `app/collectors/scheduler.py`（build_scheduler 注册）。以下为汇总，改动代码后必须同步更新。

| 时间 | 任务id | 功能 | 说明 |
|---|---|---|---|
| 08:30 | pretrade | 盘前增量日K | mon-fri |
| **09:15** | due_reminder | **到期提醒推送**（读日程清单 due_date=今天则推送） | 每日 |
| **09:20** | evolution_check | **morning 进化核验 + 微信提醒**（淘汰0.3则告警） | mon-fri |
| 09:26 | morning_screen | 早盘宝竞价选股 | mon-fri, 9:25-9:45 窗口 |
| 09:30-15:00 | intraday | 盘中分钟线+预警 | mon-fri 每3分钟 |
| 14:30 | tail_screen | 盘尾宝 | mon-fri |
| 15:35 | posttrade | 盘后全市场日K | mon-fri |
| 15:40 | minute_archive | 分钟线归档+清理 | mon-fri |
| 15:50 | risk_snapshot | 风控权益快照+回撤预警 | mon-fri |
| 16:20 | market_struct | 市场结构采集 | mon-fri |
| 16:35 | trap_data | 排雷数据采集 | mon-fri |
| 15:30-22:00 */30 | concept_backfill | **概念板块成分股增量补全**（每30分钟一批20板块，跳过已采防封） | 每日 |
| 19:30 | enhance_refresh | 增强数据时效刷新 | 每日 |
| 20:00 | daily_data_ready | 今日数据就绪兜底 | 每日 |
| 20:05 | strategy_evolution | **进化闭环**（记录→回填→技能→中枢→参数） | mon-fri |
| 20:10 | daily_review | 复盘推送 | mon-fri |
| 20:15 | emotion_daily / morning_stat | 情绪落库 / 早盘当统计 | mon-fri |
| 20:30 | indicator_refresh | 全市场指标预计算 | 每日 |
| 21:00 | daily_check | 数据自检+进化兜底+消息闭环+股票列表 | 每日 |
| 21:05 | stock_list_refresh | 股票列表增量 | 每日 |
| 03:00 | cleanup_caches | 缓存清理（勿删 frontend/dist） | 每日 |
| 03:30 | backup | 数据库备份（保留7份） | 每日 |
| */5 | heartbeat | 心跳自检 | 每5分钟 |

> **提醒准时性保障**：延时工作 D1-D3 由 due_reminder 在 due_date 当天 09:15 推送；D4 由 evolution_check 每天 09:20 核验。二者到点即推，不遗漏。
