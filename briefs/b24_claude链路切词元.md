# b24 · claude 链路切「词元」中转（词元优先 + 旧链路兜底）

- 发起：DSH（驻场运维），2026-12-07
- 依据：老大 2026-12-04「还有 dsh 本体配置了词元的中转站，以后只走词元」+ 12-04 21:35 claude 全空事故（代理没开、4sapi 直连不通）
- 性质：**改 claude 调用链路**，不改业务逻辑

## 背景（事故证据）

2026-12-04 21:35 模型判断：claude `target=0`、`logic=0`（根本没拿到回答）。
calc 日志：4sapi 直连 3 次失败 → **「直连失败且无可用代理（候选为空），本条链路放弃」**；实测 7897/7890/1080 全 closed、系统代理关闭。

## 词元配置（已亲验）

| 项 | 值 |
|---|---|
| provider | `ciyuan-claude`（词元 · Claude 20x / Opus 5.5 专线） |
| API 格式 | `anthropic-messages`（与现有 `_ask_claude_anthropic` 完全兼容） |
| baseURL | `https://ciyuanweb.cn` |
| 模型 | `claude-opus-5-5`（另有 claude-opus-5 / claude-fable-5.x） |
| key | `CIYUAN_CLAUDE_API_KEY`（老大已写入 `stock-tool\.env`，51 字符） |

**探针结果（改代码前先测）**：
- `POST https://ciyuanweb.cn/v1/messages` 直连 **HTTP 200**，返回「收到」
- `x-api-key` 与 `Authorization: Bearer` **两种都通**
- `claude-opus-5-5` / `claude-opus-5` 两个模型都可用
- **不需要代理**

## 改法

`backend/app/services/llm_service.py`：

1. 加常量 `CIYUAN_BASE_URL`、`CIYUAN_CLAUDE_MODEL`
2. 加 `_ciyuan_key()`：先读环境变量，再读项目 `.env`（不硬编码 key）
3. `ask_claude()` 开头加**词元优先**段：直连一次，成功即返回
4. **保留旧链路兜底**（llmapi.pro → 4sapi 直充 → 代理回试）—— 不删，防词元单点故障

## 怎么算改完（判据）

1. **函数级**：`ask_claude("只回复两个字：收到")` 返回非空且含「收到」，calc 日志出现「词元…成功」
2. **端到端**：跑一次 `run_daily_judgment('2026-12-04')`，claude 行 `target` 非空
3. 旧链路代码仍在（可 grep 到 4sapi / 代理回试），未被删除

## 回滚

快照 `backups/code-snapshots/dsh/llm_service.py.bak-dsh-r5-20261207`；回滚 = 拷回。
或：删掉 `.env` 里的 `CIYUAN_CLAUDE_API_KEY` ⇒ 词元段自动跳过（`_ciyuan_key()` 返回空），行为回到旧链路。

## 风险

低。词元段只加在链路最前面，失败会自然落回旧链路；key 缺失时整段跳过。

---

*DSH · 2026-12-07 · b24*

## 执行结果（回执 · 2026-12-07）

| 判据 | 实测 |
|---|---|
| 词元 key 读取 | ✅ 读到（51 字符，来自 `stock-tool\.env`） |
| 函数级：`ask_claude("只回复两个字：收到")` | ✅ 返回「收到」，calc 日志：`模型调用经词元成功（base=https://ciyuanweb.cn model=claude-opus-5-5）` |
| 端到端：`run_daily_judgment('2026-12-04')` | ✅ claude **343 字** / gpt 116 字（此前 claude 为 0） |
| 旧链路保留 | ✅ grep 仍可见 llmapi.pro / 4sapi / 代理回试，未删除（词元失败自动回落） |

**生效范围**：模型判断由独立脚本进程跑 ⇒ **无需重启后端即生效**；后端服务进程内的 `llm_service` 若被 API 直接调用，需下次重启才换新（不影响 21:35 定时链）。

**未验项**：没实测「词元失败 → 自动回落旧链路」这条路径（要模拟词元 5xx 才行，风险低但没验）。
