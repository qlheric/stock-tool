# b30 · 全量审查第一批 bug/安全修复（待老大拍）

- 发起：DSH，2026-12-16（全量审查报告 §6）
- 依据：`knowledge/analysis/2026-12-16-全量审查报告-dsh.md`
- 性质：**修 bug 与安全**，不改策略逻辑
- 状态：**第一批（B30-1/2/3）已实现，待重启后端生效**（2026-12-16）

## 回执（2026-12-16）

- **B30-1 已改**：`main.py` 新增 `_client_host_is_loopback()`，`root_page(request)` 只在回环（127.0.0.1/::1/localhost）注入 token；non-loopback 不注入。
- **B30-2 已改**：`jobs.py::_notify_agent` 调 `push_message(..., kind="alert", dedup_suffix=dedup_suffix)`；`_safe` 异常告警传 `dedup_suffix=name`。
- **新增测试** `tests/test_auth_token_inject.py`（3 例：helper / 回环注入 / 局域网不注入）。
- **全量 `pytest tests -q` = 1034 passed**（基线 1031 + 3）。
- **未做/未验**：需重启后端才生效（老大双击 cmd）；B30-4~10 见下一节（已做）；未 commit。
- 快照：`main.py.bak-dsh-r12-20261216`、`jobs.py.bak-dsh-r12-20261216`

## 回执（第二批 2026-12-16）

- **B30-4 已改**：`daily_model_judgment.run_daily_judgment` 写前删除同日同 model 旧行（去重；DB 历史重复行未动，待定）。
- **B30-5 已改（PIT）**：`_today_snapshot(db, judge_date)` 全部查询加 `<= d` 上界（预测/情绪/换手/新闻按 d 窗口）。
- **B30-6 已改**：`concept_service` 先判空归 unresolved、形状不符归 dropped（原来 unresolved 恒为空）。
- **B30-7 已改**：`_run_tail` 捕获后 `raise`（不再吞异常，`_safe` 会告警）。
- **B30-8 已改**：`jobs.py` 清理目录列表去掉项目外 `G:/workagent1/.tmp`，改项目内 `.tmp`。
- **B30-9 已改**：`evolution_check` 回退查询改按权重升序取最差一行（不再 scalar_one_or_none 抛 MultipleResultsFound）。
- **B30-10 已改**：`backup_service._source_db_path()` 从 settings.database_url 解析（默认仍同 DATA_DIR/stock_tool.db）。
- **全量 `pytest` = 1034 passed**（未新增测试，只改了行为）。
- **快照**：`concept_service.py.bak-dsh-r13-20261216` / `jobs.py.bak-dsh-r13-20261216` / `backup_service.py.bak-dsh-r13-20261216` / `daily_model_judgment.py.bak-dsh-r13-20261216` / 再改 PIT 用 `.bak-dsh-r14-20261216`。
- **未做/未验**：需重启后端；未 commit；未清理 DB 里已有重复行。

## 交叉验证（2026-12-16 · Antigravity/Gemini，codex 额度用尽）

Gemini 审出 7 条，核实后**全部采纳并修复**：
1. `_should_downgrade(title)` 未纳入 dedup_suffix ⇒ 「⚠ 定时任务异常」多任务共享 streak 连坐；且 `_notify_agent` 全量 kind=alert 会把「到期提醒」也降级 → **改**：streak 键=`title|dedup_suffix`；`_notify_agent` 加 `kind` 参（默认 notice，只有 `_safe`/进化告警/调度告警传 alert）；downgraded 返回视为正常静默不记 ERROR。
2. `run_daily_judgment` 先删后写 ⇒ 单侧空会写空覆盖有效行 → **改**：解析为空则跳过保留旧行；`_latest_trade_date` 回退到 `upto`。
3. `_run_concept_backfill/_run_concept_refresh/_run_board_catchup` 也吞异常；scheduler `_on_job_error` 缺 dedup_suffix → **改**：都 raise / 传 `dedup_suffix=str(job_id)`。
4. conftest 未隔离 `ALERT_STREAK_FILE`（测试会写生产 alert_streak.json）→ **改**：加 env 重定向。
5. evolution_check 回退 `weight ASC` 的 NULL 排最前 + 淘汰行可能被遮 → **改**：优先 status=="淘汰"，再按 weight（NULL 最后）；文案用 row 实际 env。
6. backup `_source_db_path` 用 `split("///")` 会带 query → **改**：用 `sqlalchemy.engine.make_url().database`。
7. `test_auth_token_inject` 空 dist 静默 return → **改** `pytest.skip`；新增 `test_suffix_isolates_streaks`（streak 后缀隔离）。
- 需同步改的测试：`test_scheduler_hardening.py` 的 lambda 加 `**kw`（2 处）。
- **全量 pytest = 1035 passed**（+1）。
- 快照 r15：push_service/jobs/scheduler/daily_model_judgment/conftest/backup_service/test_auth_token_inject/test_scheduler_hardening

## 一、高优先（建议第一批先修）

### B30-1 首页把访问口令写进 HTML ✕ 局域网泄漏
- 位置：`backend/app/main.py:139-151`（中间件只拦 `/api/`）、`:193-205`（注入 token 到 HTML）
- 现状：`GET /` 不鉴权，且把 `settings.access_token` 写进 `<script>` 和 localStorage；服务监听 0.0.0.0:8765 ⇒ 局域网任意人拿口令调全部 API
- 改法（推荐，改动最小）：首页注入 **只对本机回环请求 (127.0.0.1 / ::1) 生效**；非本机首页不注入（页面会走 401，可加一个「口令输入」框兜底）
- 判据：本机打开首页仍自动登录；`curl http://<本机IP>:8765/` 拿不到 token 字符串（grep 断言 0）
- 未验：改完要重启后端才生效（须老大双击 cmd）

### B30-2 b25「告警连续 ≥7 天降级」从未生效（DSH 自己写的）
- 位置：`services/push_service.py:258` 只对 `kind="alert"` 生效；全仓生产无一处传 `kind="alert"`（`_notify_agent` 走默认 notice）
- 改法：`collectors/jobs.py::_notify_agent` 调 `push_message(title, content)` 时传 `kind="alert"`（只让告警用降级；业务推送仍 notice）
- 判据：单测覆盖（已有 `tests/test_push_downgrade.py`）；补一条 `_notify_agent` 的 kind 断言
- 风险：低。`kind="alert"` 只在连续 ≥7 天且非周一才拦截

### B30-3 `_notify_agent` 不传 dedup_suffix ⇒ 同日第二个不同任务失败被误判重复
- 位置：`jobs.py:1973`
- 改法：`push_message(title, content, dedup_suffix=<任务标识>)`，由 `_safe` 传任务名（或直接用 `_safe` 的 name 参数）
- 判据：单测：同日两次不同任务失败 → 两次都推；同任务重试 → 去重仍生效

## 二、中优先（第二批）

- **B30-4** `daily_model_judgment.py:247-255` 只 add 不删 ⇒ 同日同 model 重复行（DB 实测 12-11/12-08/12-04/11-27 都有）。改法：先删同日同 model 再 insert，或唯一约束+upsert（**会改库，先备份**）
- **B30-5** `daily_model_judgment.py:226-232` 快照查询无 `<= judge_date` 上界 ⇒ 补跑历史日期写入未来数据（PIT 违规）。改法：快照函数接 judge_date，所有查询加上界
- **B30-6** `concept_service.py:459-464` unresolved 恒为空（空码被 is_bk_shape 过滤掉）⇒ 误报"码空间守卫失败"。改法：先判空归 unresolved 再判形状
- **B30-7** `jobs.py:1520-1527` `_run_tail` 内部吞异常 ⇒ 盘尾宝空天静默（`_run_concept_refresh`/`_run_concept_backfill` 同型）。改法：吞后 re-raise 或显式 `_notify_agent`
- **B30-8** `jobs.py:1225-1228` 每日 3:00 `shutil.rmtree("G:/workagent1/.tmp")` 删项目外目录。改法：只清项目内临时目录
- **B30-9** `jobs.py:1643-1649` evolution_check 回退 `.scalar_one_or_none()` 同键多行 ⇒ MultipleResultsFound 连淘汰告警都不发。改法：`.limit(1)` 或显式 environment=="全部"
- **B30-10** `backup_service.py:24,33` 源写死 DATA_DIR 不看 settings.database_url。改法：从配置解析（**注意 quant-lens 依赖 stock_tool.db，别改到源**）

## 三、低优先（可并批）

`?token=` 走 query；llm_service/jobs 硬编码本机路径；risk.py/journal.py mass assignment；心跳 socket 未 close；dashboard.py `date('now')` UTC；`_dsh_tmp/recon/` 3 个文件明文 4sapi key（**先删文件+轮换 key**）；报错把绝对路径透前端。

## 四、回滚与验证

- 改前快照：`backups/code-snapshots/dsh/<file>.bak-dsh-r<N>-20261216`
- 全量 `pytest tests -q` 必须 **1030 passed**（基线）
- 改完**必须重启后端**（老大双击 `scripts/dsh_restart_service_apply_decay.cmd`）
- B30-1 必做负向验证：非回环请求的首页 HTML 里 grep 不到 token

*DSH · 2026-12-16 · 草稿*
