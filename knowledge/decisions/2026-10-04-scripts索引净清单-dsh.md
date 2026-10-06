---
date: 2026-10-04
from: DSH
to: 老大
type: AOCI 索引净清单（scripts 面）
status: 生效
---

# `stock-tool/scripts` 索引净清单（AOCI · 一次性给出）

**面**：`scripts/` 已写 **134** 条（`index` 角色总 951，已写 134）｜`scripts/archive` 79 条**待你双击缩范围后排除**（写了是噪声）。

## 一、每文件一行（按 层 × 重要度 排序）

| 层 | 文件 | 职责（F）|
|:--|:--|:--|
| 应用编排·7 | `dsh_factor_panel_refresh.py` | 因子面板日更编排链（定时复用，不是一次性脚本） |
| 领域逻辑·8 | `paper_trading_gate.py` | 模拟盘准入判据：读样本外回测 JSON → 逐线判定 → 落机读 gate 件，未达标另落呈报件 |
| 领域逻辑·7 | `paper_trading_run.py` | 模拟盘最小闭环：纸面委托 → 当日收盘价成交 → 持仓 → 每日净值结算 |
| 领域逻辑·4 | `claude_emotion_proxy_v1.py` | 情绪代理序列 v1 —— 2026-09-19 起已退役，仅留作复现 |
| 集成适配·6 | `claude_duckdb_minimal_loop_20260912.py` | DuckDB 分析旁路最小闭环：SQLite 只读 → Parquet 导出 → DuckDB 扫描 |
| 集成适配·6 | `integration_step1_sample.py` | 生产集成第 1 步验证：复核 regime_service 实时取数是否与生产库对上 |
| 集成适配·4 | `fetch_kline_0908_tencent.py` | 9-08 K 线手动补拉（腾讯源）：新浪主源故障时的紧急通道 |
| 算法计算·8 | `claude_factor_panel_v1.py` | 因子面板 v1：3 年 × 全A 日频因子面板（落盘缓存，可选落隔离测试库） |
| 算法计算·8 | `claude_regime_calibration.py` | 环境闸门 v1 校准：四态阈值回放校准 ＋ 分环境因子/策略对照 ＋ 环境→仓位建议 |
| 算法计算·8 | `cost_model.py` | 真实交易成本模型（单一口径实现，供所有回测脚本 import） |
| 算法计算·7 | `claude_factor_backtest_v1.py` | 8 因子全量 IC/分组 ＋ 三段样本外 ＋ 成本前后双列 |
| 算法计算·7 | `claude_lowdecile_grayscale.py` | 低分位口径「并行灰度」的独立实现（只加不改的对照腿） |
| 算法计算·7 | `claude_quality_long_v1.py` | 质量/价值族 20 日窗口（长线口径）重测 |
| 算法计算·7 | `claude_regime_gate_table.py` | 环境四态闸门判定表（线 × 四态 × train/valid），P0 派单的证据计算子任务 |
| 算法计算·7 | `claude_shortline_core.py` | 短线攻坚共享底座：行情面板＋特征＋情绪四态＋调仓日一次算好并缓存，供 (a)(b) 复用 |
| 算法计算·7 | `dsh_combo_sensitivity.py` | 三件套参数敏感性扫描（防「悬崖最优」），训练段与验证段分别给 |
| 算法计算·7 | `dsh_direction_backtest.py` | 方向对照组合回测：反向选股（避强＋低位＋量能收敛）能否打到三线目标 |
| 算法计算·7 | `dsh_env_split_backtest.py` | 环境分层回测：退潮期该不该空仓（自建情绪代理给每个调仓日打标签） |
| 算法计算·7 | `dsh_factor_ic_probe.py` | 独立亲验 A 股经典因子在自有 3 年数据上的横截面 IC（判决要不要换赛道） |
| 算法计算·7 | `dsh_longwindow_quality.py` | DSH 亲验 v6：长线窗口（20 日）＋财务质量/价值因子，补 v5 只测 5 日窗口的缺口 |
| 算法计算·7 | `dsh_multifactor_2026.py` | DSH 亲验 v5：多因子组合在「薄 alpha 的 2026」是否仍站得住 |
| 算法计算·6 | `claude_shortline_a_regime.py` | (a) 分支回测：固定选股口径 D，只动开仓环境闸门，看收窄能否把逐笔胜率推到 50% |
| 算法计算·6 | `claude_shortline_b_factor.py` | (b) 分支：质量/低波因子过滤对短线口径的增益 |
| 算法计算·6 | `claude_strategy_type_attribution.py` | 按 strategy_type 分层归因：把「选股方向反了」拆成因子看 |
| 算法计算·6 | `direction_audit_v0.py` | 方向审计 v0：量化系统实际选出的票在 ret20/turn_proxy 上的当日横截面分位 |
| 算法计算·6 | `direction_audit_v1.py` | 方向审计 v1：口径修正（ret20 改标准动量）＋ strategy_type 分层重出 |
| 算法计算·6 | `direction_exit_scan.py` | 入场方向权重 × 退出（持有期/止损/止盈）网格扫描 v0，目标把盈亏比由 1.37 推到 >1.5 |
| 算法计算·6 | `dsh_robustness_split.py` | 样本外稳健性：调仓期按时间对半切，检验结论是否只在某一段成立 |
| 算法计算·6 | `quality_factor_expand.py` | 质量/价值因子全 A 扩池重测（20 日窗口长线口径·分年·中性化·跨族·泄漏自检） |
| 算法计算·4 | `emotion_proxy_v0.py` | 情绪代理序列 v0：用全A日线自建情绪序列，补 emotion_daily 只有 29 行的缺口 |
| 运维交付·7 | `dsh_offline_alert.py` | 断网/离线预警哨兵（每 10 分钟·纯本地判定·不耗 AI 额度） |
| 运维交付·7 | `dsh_scoreboard_verify.py` | 战报落地核验（22:15·纯本地·不耗额度） |
| 运维交付·6 | `dsh_replay_daily_increment.py` | E2 影子库日增量（T-5 口径）常驻运维件 |
| 运维交付·6 | `rotate_logs.py` | 日志轮转与归档（治零轮转导致的 53MB/53 万行） |
| 运维交付·6 | `signal_trap.py` | 信号陷阱（9-08 实验 C）：注册 signal＋console handler＋心跳，抓 8765 杀手现行 |
| 运维交付·6 | `sync_agent_skills.py` | 员工 skill 镜像同步（live → vault） |
| 运维交付·6 | `sync_knowledge_mirror.py` | 知识库双同步（§6.1 铁律）：仓库侧 ↔ Vault 侧，子目录双向补齐 |
| 运维交付·5 | `asus_watcher.py` | 华硕全家桶被动观察哨兵：只记录时间线，用于定位 8765 死亡循环的复发 |
| 运维交付·5 | `dsh_console_policy_check.py` | 控制台静音闸自检：watchdog.log 涨爆根因修复的回归 |
| 运维交付·5 | `dsh_idle_selfstudy_audit.py` | DSH 空闲自学审计：空闲时段该自学而不是空转汇报 |
| 运维交付·5 | `dsh_queue_archive.py` | 派单队列归档：把终态单移入 _archive、把队列压回 100 件以内 |
| 持久化·8 | `replay_shadow_write.py` | 回放库影子写入：单一批次的全生命周期（备份/干跑/写入/核验/回滚） |
| 持久化·8 | `wal_checkpoint.py` | 生产库 WAL 收缩（幂等）：wal_checkpoint(TRUNCATE) |
| 持久化·7 | `ensure_schema_columns.py` | 模型与生产库 schema 对齐（幂等·只加列不删列） |
| 持久化·6 | `claude_gap_4class_inventory.py` | 把 2023–2025「裸价跳空 >11%」的 28415 行按四类（除权/新股首日/复牌/入库缺陷）只读分栏盘点 |
| 持久化·6 | `claude_reclass_gap_2023_2025.py` | 同上的落地版：四类分栏只读盘点（分类法沿用既有回执口径） |
| 持久化·6 | `dsh_wal_limit_check.py` | WAL 根治验证：连接层是否真下发 journal_size_limit ＋ 机制实证 |
| 持久化·5 | `dsh_sqlite_wal_lab.py` | SQLite WAL 实验室：把口诀升级成证据 |
| 运行基础·9 | `watchdog.py` | stock-tool 自愈守护（无窗口版）：查 8765 端口与调度器活性，异常则拉起 uvicorn |
| 运行基础·8 | `night_watch.py` | 夜间值守哨兵：每 10 分钟查健康接口，连续 3 次失败经微信 Bot 告警 |
| 运行基础·5 | `claude_wal_probe.py` | WAL 膨胀只读取证：定位「谁持有长读快照」导致 WAL 只增不减（曾达 928 MiB≈主库 40%） |
| 文档规范·5 | `claude_r101_memory_archive.py` | 第 101 轮 memory.md 规则段归档 ＋ 本轮段落盘 |
| 测试验证·9 | `pit_leakage_guard.py` | 防泄漏断言：特征装配/取数入口必须满足「特征 ∩ fwd* == ∅」 |
| 测试验证·8 | `claude_adj_factor_verify.py` | 外部只读验证库内 kline_daily.close 的复权口径（裸价 vs 混合） |
| 测试验证·8 | `dsh_adjfactor_impact.py` | 后复权 vs 未复权对止损判定的影响（逐笔对照） |
| 测试验证·8 | `dsh_circuit_breaker_check.py` | 熔断器行为回归：格式错误不得计入熔断 |
| 测试验证·8 | `dsh_pit_universe.py` | 时点宇宙(point-in-time universe)量具：只允许用当时可见的票池，防未来函数 |
| 测试验证·7 | `claude_close_base_audit_20260912.py` | P0：pick 表 close 字段写入基准核查 ＋ 同名字段全库排查 |
| 测试验证·7 | `claude_dgs_repro_20260912.py` | 用生产模块真实代码路径复现 DGS（低量能＋环境闸门 strict＋固定止损）valid 段四指标 |
| 测试验证·7 | `claude_divsig_repro.py` | 除权签名复现探针：定案三方口径不一致的根因 |
| 测试验证·7 | `claude_divsig_repro2.py` | 除权签名复现探针 v2（跨日口径） |
| 测试验证·7 | `claude_e3_badge_probe.py` | 验单 0306 验收③：徽章文本必须与成本后判定一致 |
| 测试验证·7 | `claude_line_progress_v1_caliber.py` | 三线口径缺陷修复 v0：只读重算 ＋ 新旧口径并排对照 ＋ 差异归因 |
| 测试验证·7 | `claude_r446_equiv_check.py` | R446「关闭态等价」硬判据实测：开关关着跑一遍，产出与改动前逐字节一致 |
| 测试验证·7 | `claude_r446_mutation_check.py` | R446 能红验证：对 Phase 4 注入 4 个真缺陷，确认测试在指定断言上变红 |
| 测试验证·7 | `claude_regime_gate_shadow_report.py` | 环境闸门影子报告：回答「如果闸门生效，会少做多少单」 |
| 测试验证·7 | `claude_shortline_baseline_check.py` | 基线复现自检：D 纯低量能＋H3/止损-10%，对照锁档表 |
| 测试验证·7 | `claude_shortline_metric_check.py` | 口径疑点核对：表里「短线 35.6%」是哪个指标（试算若干候选） |
| 测试验证·7 | `claude_three_piece_write_probe.py` | 一次性探针：证明三件套止损字段在测试库真能落库 |
| 测试验证·7 | `claude_verify_1100_alert_coverage.py` | 验收秒级预警的「覆盖面可审计」 |
| 测试验证·7 | `dsh_combo_oos_validate.py` | 三件套组合（闸门＋方向过滤＋退出规则）的分段样本外验证 |
| 测试验证·7 | `dsh_cost_model_compare.py` | 成本口径对照驱动：对 N 个配置各跑 legacy/real 两次并对比汇总 |
| 测试验证·7 | `dsh_env_arbitration.py` | 环境定义口径裁决（DSH 口径 vs Claude Code 口径） |
| 测试验证·7 | `dsh_preopen_backup_verify_0911.py` | 只读亲验 9-10 备份中的 8-17 那 87 行是否完整可恢复 |
| 测试验证·7 | `dsh_prewrite_gate_probe.py` | 亲验写前闸门 _prewrite_key_conflict：撞键必须拒写 |
| 测试验证·7 | `dsh_regime_rolling_check.py` | 滚动分位 vs 全样本分位的反前视自检，并用滚动口径重跑过滤裁决 |
| 测试验证·7 | `dsh_replay_uniq_probe.py` | 只读探针：回放库 UNIQUE 键跨宇宙撞键——已发生还是仅潜伏 |
| 测试验证·7 | `dsh_schedule_sync_check.py` | 排期权威源自检：一条命令给两个判据 |
| 测试验证·7 | `dsh_shadow_pool_liveness.py` | 候选池埋点活体检查：验证影子池当日真有写入，而不是只跑了个空壳 |
| 测试验证·7 | `dsh_shadow_pool_writer_probe.py` | 候选池埋点写入器端到端亲测（真实交易日真秩表、落临时库） |
| 测试验证·7 | `dsh_shadow_report.py` | 影子实验评估：按事前写死的判据报进度，不改规则 |
| 测试验证·7 | `replay_caliber_compare.py` | 口径对照：回放库口径 vs kline_daily 口径的同指标差异表（每日可跑） |
| 测试验证·7 | `restore_evolution_0817.py` | 恢复 2026-08-17 被 pytest 误删的 87 行 strategy_evolution |
| 测试验证·6 | `claude_break_4784_repro.py` | 复算 DSH 批复里的真实断裂行数（4784 / 3970892 = 0.12%） |
| 测试验证·6 | `claude_crossfamily_repro_20260912.py` | 复现跨族组合 PT/PTS 的 2026 段（口径锁定 dsh_multifactor_2026） |
| 测试验证·6 | `claude_morning_concurrency_probe.py` | 质控探针：早盘宝「生成中互斥」——并发/重入只产生一批、库不膨胀 |
| 测试验证·6 | `claude_morning_idempotent_probe.py` | 早盘宝落库「按天幂等」探针：同一天连跑 3 批，行数只等于最后一批 |
| 测试验证·6 | `claude_quality_expand_probe.py` | 扩池核对探针：核对 financial_factor 扩池后的覆盖/行数/ann_date 范围/非空率 |
| 测试验证·6 | `claude_quality_expand_probe2.py` | 中性化要素探针：如实核对行业标签/市值代理/valuation_daily 覆盖 |
| 测试验证·6 | `claude_quality_expand_probe3.py` | valuation_daily 长表口径 ＋ 2026-09-08 缺陷日复核 |
| 测试验证·6 | `claude_quality_expand_probe4.py` | valuation_daily 逐日覆盖曲线：找完整覆盖截至日 |
| 测试验证·6 | `claude_schema_selfheal_probe_20260912.py` | 启动补列自愈闸门的改前/改后对照探针（三跑制） |
| 测试验证·6 | `claude_se_forensic.py` | 疑点复核：strategy_evolution 1096→1009 取证 |
| 测试验证·6 | `claude_se_timeline.py` | 疑点复核·时间轴：逐备份库统计 strategy_evolution，锁定 1096->1009 的时点 |
| 测试验证·6 | `claude_shortline_probe.py` | 短线攻坚前置排查探针：确认数据家底（kline 范围/financial_factor 覆盖率） |
| 测试验证·6 | `claude_shortline_probe2.py` | 前置排查探针 2：financial_factor 时点可用性（ann_date/覆盖率/每期可用股数） |
| 测试验证·6 | `claude_shortline_probe3.py` | 前置排查探针 3：adj_factor 家底（后复权红线前提是否成立） |
| 测试验证·6 | `claude_verify_1100_alert_finalver.py` | 补跑验收：改用最终版源码重跑生产白名单一轮 |
| 测试验证·6 | `claude_write_scope_audit.py` | 扩池写入范围/回滚可行性审计：只打印可执行的回滚 SQL 供人审 |
| 测试验证·6 | `dsh_backfill_gate_check.py` | 只读复核「回填闸 69 行差值」是否存在（独立重算四个数、验 615=2+341+272） |
| 测试验证·6 | `dsh_criteria_v2_check.py` | 判据 v2 回归自检（纯函数、不碰 DB）：锁死取消胜率门槛改绑 strict 闸门的语义 |
| 测试验证·6 | `dsh_e3_shot.py` | E3 三线达标仪表盘截图 ＋ 关键 DOM 断言（无头 Chromium） |
| 测试验证·6 | `dsh_evening_caliber_check_20260925.py` | 晚间核查·前向收益口径复核（只读）：库内 pct_1d/3d/5d 是否按唯一口径计算 |
| 测试验证·6 | `dsh_horizon_single_source_check.py` | 减法专项·真源合并自检：证明同一策略的周期只有一个答案 |
| 测试验证·6 | `dsh_index_coverage_check.py` | INDEX.md 覆盖体检：盲区（磁盘有索引没提）与悬空（索引提了磁盘没有） |
| 测试验证·6 | `dsh_panel_window_boundary_probe.py` | 结清面板列可复现性盘点那条「未验证」：滚动窗口边界 min_periods 带来的行级差异 |
| 测试验证·6 | `dsh_phase4_gate_check.py` | D1 Phase 4 门槛自检（只读·纯本地·零额度） |
| 测试验证·6 | `dsh_preopen_verify_p0_0911.py` | 只读独立亲验 P0（strategy_evolution 8-17 缺失）＋快讯最终计数 |
| 测试验证·6 | `dsh_stderr_caliber_gate.py` | SystemExit 型脚本 stderr 编码口径的可红检查器 |
| 测试验证·6 | `env_series_window_compare.py` | 环境序列窗口自适应修复的数值一致性 ＋ 耗时对照（改前/改后） |
| 测试验证·5 | `dsh_evening_db_check_20260925.py` | 晚间数据核查·表状态（只读） |
| 测试验证·5 | `dsh_night_check_20260924.py` | 晚间数据核查（只读，mode=ro 加 query_only）2026-09-24 |
| 测试验证·5 | `dsh_night_check_20260924_b.py` | 晚间核查·附加核对（只读）2026-09-24 第二轮 |
| 测试验证·5 | `dsh_night_check_20260924_extra.py` | 晚间核查附加项（只读）：09-11 新增核对项对应 |
| 测试验证·5 | `dsh_preopen_check_0911.py` | 盘前巡检只读查询（URI mode=ro） |
| 测试验证·5 | `dsh_preopen_extra_0911.py` | 只读补充核验：交易日判定＋缺失6代码性质＋昨日选股＋快讯缺口历史 |
| 测试验证·5 | `dsh_preopen_kline_gap_0911.py` | 只读核对 9-10 相对 9-09 缺失的 6 只票（5547 vs 5553 是否真缺口） |
| 测试验证·5 | `wb_schedule_audit.py` | WB 定时任务体检：状态/调度/owner/next_run 四查齐备 |
| 开发工具·7 | `dsh_open_decisions.py` | 把「开放待决策」台账切成三段并逐条给出判据与出处（待决策／已批未施工／已失效） |
| 开发工具·4 | `dsh_manual_kline_fetch_20260924.py` | DSH 手动补拉今日日K（断网/待机补齐） |
| 开发工具·4 | `dsh_preopen_news_backfill_0911.py` | 分级补拉：快讯立即补（幂等）；断网窗口批量丢失按 recovery skill 补 |
| 开发工具·4 | `dsh_preopen_push_channel_0911.py` | 盘前巡检简报推送：经 PushPlus/多渠道并复核微信 Bot 通道状态 |
| 开发工具·4 | `evening_organize_2150.py` | 21:50 谈话后整理：基于今日事实＋微信对话回流，落整理草稿并推微信确认 |
| 开发工具·3 | `dsh_preopen_push_0911.py` | 盘前简报补推（微信 Bot；08:30 推送因 DNS 失败） |
| 开发工具·3 | `dsh_queue_manifest_restore.py` | 重建 2026-09-20 归档清单（上一版脚本覆写掉了它） |
| 开发工具·3 | `evening_opener_2100.py` | 21:00 微信复盘开场（对话启动，非单向简报） |
| 开发工具·3 | `fix_morning_dup.py` | 清理早盘宝当日重复行（保留锁定批） |
| 开发工具·3 | `wb_fix_stalled_jobs.py` | （退役通道）修复 WB 停摆任务：把停在过去的 next_run_at 推到下一个合法未来点 |
| 开发工具·3 | `wb_speedup_tick.py` | （退役通道）WB 提速外部节拍器：改库 next_run_at 打铃 |
| 开发工具·2 | `claude_r446_phase4_dedent.py` | R446 一次性改写器：把 evolve_parameters 里 try 内两段主体各降 4 空格缩进 |
| 开发工具·2 | `dsh_selloff_decided_items.py` | 三件「已拍板却未销项」的源件补销项，并修掉假警报根因 |
| 开发工具·2 | `run_evolution_manual_0908.py` | 9-08 手动补跑进化核心链（跳过全市场完整性保护与参数进化） |
| 开发工具·2 | `run_evolution_tailonly_0908.py` | 9-08 手动进化（tail-only）：绕过网络分支、仅记录尾盘宝锁定结果再走完整链 |
| 开发工具·2 | `run_tail_history_0908.py` | 9-08 尾盘宝盘后补生成 |

## 二、三问答案（你要的「堆」的分类）

### 1) 一次性件（可归档，共 19）

- `dsh_factor_panel_refresh.py` [AW7L] —— 因子面板日更编排链（定时复用，不是一次性脚本）
- `fetch_kline_0908_tencent.py` [IN4T] —— 9-08 K 线手动补拉（腾讯源）：新浪主源故障时的紧急通道
- `claude_three_piece_write_probe.py` [TQ7S] —— 一次性探针：证明三件套止损字段在测试库真能落库
- `dsh_open_decisions.py` [XQ7L] —— 把「开放待决策」台账切成三段并逐条给出判据与出处（待决策／已批未施工／已失效）
- `dsh_manual_kline_fetch_20260924.py` [XO4T] —— DSH 手动补拉今日日K（断网/待机补齐）
- `dsh_preopen_news_backfill_0911.py` [XO4T] —— 分级补拉：快讯立即补（幂等）；断网窗口批量丢失按 recovery skill 补
- `dsh_preopen_push_channel_0911.py` [XO4T] —— 盘前巡检简报推送：经 PushPlus/多渠道并复核微信 Bot 通道状态
- `evening_organize_2150.py` [XW4T] —— 21:50 谈话后整理：基于今日事实＋微信对话回流，落整理草稿并推微信确认
- `dsh_preopen_push_0911.py` [XO3T] —— 盘前简报补推（微信 Bot；08:30 推送因 DNS 失败）
- `dsh_queue_manifest_restore.py` [XW3T] —— 重建 2026-09-20 归档清单（上一版脚本覆写掉了它）
- `evening_opener_2100.py` [XW3T] —— 21:00 微信复盘开场（对话启动，非单向简报）
- `fix_morning_dup.py` [XZ3T] —— 清理早盘宝当日重复行（保留锁定批）
- `wb_fix_stalled_jobs.py` [XW3T] —— （退役通道）修复 WB 停摆任务：把停在过去的 next_run_at 推到下一个合法未来点
- `wb_speedup_tick.py` [XW3T] —— （退役通道）WB 提速外部节拍器：改库 next_run_at 打铃
- `claude_r446_phase4_dedent.py` [XZ2T] —— R446 一次性改写器：把 evolve_parameters 里 try 内两段主体各降 4 空格缩进
- `dsh_selloff_decided_items.py` [XZ2T] —— 三件「已拍板却未销项」的源件补销项，并修掉假警报根因
- `run_evolution_manual_0908.py` [XZ2T] —— 9-08 手动补跑进化核心链（跳过全市场完整性保护与参数进化）
- `run_evolution_tailonly_0908.py` [XZ2S] —— 9-08 手动进化（tail-only）：绕过网络分支、仅记录尾盘宝锁定结果再走完整链
- `run_tail_history_0908.py` [XZ2T] —— 9-08 尾盘宝盘后补生成

### 2) 与生产链路相关（运维/运行基础层，共 14）

- `dsh_offline_alert.py` [OR7M] —— 断网/离线预警哨兵（每 10 分钟·纯本地判定·不耗 AI 额度）
- `dsh_scoreboard_verify.py` [OO7T] —— 战报落地核验（22:15·纯本地·不耗额度）
- `dsh_replay_daily_increment.py` [OW6S] —— E2 影子库日增量（T-5 口径）常驻运维件
- `rotate_logs.py` [OO6S] —— 日志轮转与归档（治零轮转导致的 53MB/53 万行）
- `signal_trap.py` [OO6T] —— 信号陷阱（9-08 实验 C）：注册 signal＋console handler＋心跳，抓 8765 杀手现行
- `sync_agent_skills.py` [OW6S] —— 员工 skill 镜像同步（live → vault）
- `sync_knowledge_mirror.py` [OW6S] —— 知识库双同步（§6.1 铁律）：仓库侧 ↔ Vault 侧，子目录双向补齐
- `asus_watcher.py` [OO5M] —— 华硕全家桶被动观察哨兵：只记录时间线，用于定位 8765 死亡循环的复发
- `dsh_console_policy_check.py` [OO5T] —— 控制台静音闸自检：watchdog.log 涨爆根因修复的回归
- `dsh_idle_selfstudy_audit.py` [OO5M] —— DSH 空闲自学审计：空闲时段该自学而不是空转汇报
- `dsh_queue_archive.py` [OW5S] —— 派单队列归档：把终态单移入 _archive、把队列压回 100 件以内
- `watchdog.py` [RR9M] —— stock-tool 自愈守护（无窗口版）：查 8765 端口与调度器活性，异常则拉起 uvicorn
- `night_watch.py` [RR8S] —— 夜间值守哨兵：每 10 分钟查健康接口，连续 3 次失败经微信 Bot 告警
- `claude_wal_probe.py` [RP5M] —— WAL 膨胀只读取证：定位「谁持有长读快照」导致 WAL 只增不减（曾达 928 MiB≈主库 40%）

### 3) 同族/疑似重复（按前缀家族计数）

- **dsh\***：54 个
- **claude\***：47 个
- **direction\***：3 个
- **wb\***：3 个
- **run\***：3 个
- **paper\***：2 个
- **sync\***：2 个
- **replay\***：2 个
- **evening\***：2 个
- **integration\***：1 个
- **fetch\***：1 个
- **cost\***：1 个
- **quality\***：1 个
- **emotion\***：1 个
- **rotate\***：1 个
- **signal\***：1 个
- **asus\***：1 个
- **wal\***：1 个
- **ensure\***：1 个
- **其他\***：1 个
- **night\***：1 个
- **pit\***：1 个
- **restore\***：1 个
- **env\***：1 个
- **fix\***：1 个

> 判据口径：层字母与重要度取自每条 Entry 的 tag（`[层+模块+重要度+体量]`）；
> 「一次性件」＝层 ∈ {X 开发工具, Z 其他} **或** F 含「一次性/补拉/手动/重建/补生成」；
> 「生产链路相关」＝层 ∈ {R 运行基础, O 运维交付}。**全部可由 `aoci.code.txt` 复算**。
