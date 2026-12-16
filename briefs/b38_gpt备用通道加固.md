# b38 · GPT 通道加固（重试 + 代理回试 + 可选备用槽）

- 发起：DSH，2026-12-16（逐项完成未完成清单；「gpt 无备用通道」）
- 交叉审计：Antigravity（Gemini）建议——**代码侧没有已实测可用的第二 GPT 端点**，不编造；先加固主通道 + 留 env 备用槽，同时如实登记待办
- 另：**E3a 模拟盘接排期 —— 跳过**（Gemini 判定：`paper_trading_run.py` 是读静态 parquet、只买不卖的离线演示件，且三线未达标；硬接只会造假活跃。登记「受 A5 阻塞」）

## 做了什么

| 件 | 内容 |
|---|---|
| 服务 | `backend/app/services/llm_service.py`：抽 `_ask_gpt_openai(base_url, key, prompt, model, max_tokens, poster=None)`；`_gpt_fallback_cfg()` 读 env `GPT_FALLBACK_BASE_URL / GPT_FALLBACK_API_KEY / GPT_FALLBACK_MODEL`（未配 ⇒ 跳过）；`ask_gpt`：主通道直连重试 **3** 次 → 主通道 `_post_via_proxy` 代理回试 **2** 次 → 备用槽（直连 2 次 + 代理 1 次）；全失败返空串 |
| 测试 | `backend/tests/test_llm_gpt_fallback.py` 4 条：直连首次成功（1 次不重试）、直连 3 败→代理成功、主通道全败→备用槽命中、无备用配置返空 |

## 验收

- 全量 pytest：**1070 passed**（1066 + 4）
- 快照 r26：`llm_service.py.bak-dsh-r26-20261216`

## 未做 / 待办（如实）

- **没有真实的第二 GPT 端点**（未实测 200）：启用备用槽需在 `.env` 配 `GPT_FALLBACK_BASE_URL / GPT_FALLBACK_API_KEY / GPT_FALLBACK_MODEL`（本次未配置任何端点/密钥）。
- llmapi.pro 站点/账户级单点仍在（重试+代理扛不住欠费/封禁）。
