# b41 · 修复：数据合格证书 21:00 跑失败（健康尺 300s 超时被掐断）

- 发现：2026-12-16 21:50 盘后监听 —— 日志 `数据合格证书: passed=False defects=0`（21:17:27），
  证书 JSON `tool_ok=False / rc=2 / tool_error=TimeoutExpired(..., 300)`。
  即健康尺脚本 `G:/workagent1/scripts/dsh_data_health_check.py --json` 跑超 300s 被 `subprocess.run(timeout=300)` 掐断；
  02:30 手动跑时是 233s，今晚（数据更多/并发）已超 300s。⇒ 证书「defects=0」是**没跑完**，不是数据干净。
- 影响：今日（12-16）证书失真（passed=False 但缺陷计数 0）；21:00 每日 job 会一直失败。

## 改动

| 件 | 内容 |
|---|---|
| 修复 | `backend/app/services/dq_certificate_service.py`：新增常量 `HEALTH_TIMEOUT_S = 900`，`run_health_check(timeout: int = HEALTH_TIMEOUT_S)` 默认 300 → **900s** |
| 测试 | `backend/tests/test_dq_certificate.py` 新增 2 条：默认 timeout ≥ 600（monkeypatch subprocess.run 记录传入的 timeout）；超时(TimeoutExpired) ⇒ 返回 (2, None, err)（证书 passed=False，不误报真绿） |
| 快照 | `backups/code-snapshots/dsh/dq_certificate_service.py.bak-dsh-r29-20261216` |

## 验收

- 全量 pytest：**1078 passed**（1076 + 2）
- 修复后手动重跑今日证书（后台，用新 900s 超时）：见回执

## 另：概念板块源不可达（未改代码）

- 实测 `push2delay.eastmoney.com` 直连 0.2s 就 `RemoteDisconnected`（外部网络/源问题，不是代码 bug）。
- 代码里已有 2026-10-16 降级决定（停推送只记日志）+ 2026-10-01 缓存兜底（72h 上限）；
  `concept_adapter.py:303` 明载「东财 push2delay 持续不可达、概念板块低价值、有缓存兜底」。
- ⇒ 属数据源类、按 SOP 先观察是否自愈，不改代码。
