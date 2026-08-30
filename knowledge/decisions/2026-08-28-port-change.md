---
date: 2026-08-28
tags: [端口, 配置, 8000, 8765, 运维, 决策]
summary: 应要求将服务端口从 8000 改为 8765（避免端口冲突）。改动 watchdog.py 启动/探活、jobs.py 心跳检查、qr.py 默认端口、main.py 注释、make_mobile_qr.py 默认端口、vite.config.ts 开发代理、SKILL.md 手册。已重启验证：8765 上线、8000 关闭、接口正常、手机二维码已重新生成。
related: []
---

# 服务端口变更：8000 → 8765（2026-08-28）

## 背景
用户要求避免前端端口问题，8000 可能冲突。选定 **8765**（变更时空闲），全面替换。

## 改动清单
| 文件 | 改动 |
|---|---|
| `scripts/watchdog.py` | 探活默认端口 + uvicorn `--port 8765` + 日志文案（5处） |
| `backend/app/collectors/jobs.py` | `job_heartbeat` 端口检查 8765（2处） |
| `backend/app/api/routers/qr.py` | `lan_url` 默认端口 + Query 示例（2处） |
| `backend/app/main.py` | 启动/部署注释（3处，仅文档） |
| `backend/scripts/make_mobile_qr.py` | 默认端口 8765（4处） |
| `frontend/vite.config.ts` | 开发代理 target http/ws → 8765（3处） |
| `~/.dsh/skills/stock-tool/SKILL.md` | metadata.port + 技术栈 + health 地址（3处） |

## 验证（重启后）
- `http://127.0.0.1:8765/api/v1/health` → code 0；旧 8000 已无监听
- `/api/v1/market/overview`、`/api/v1/morning/screen` → code 0
- `mobile_qr.png` 已重新生成 → `http://10.254.3.212:8765`
- 前端为相对路径 API（无绝对 URL），生产 dist 无需重建

## 注意事项
- **浏览器 token 按 origin 隔离（含端口）**：换端口后 localStorage 的 stockpulse_token 失效，需在新地址重新输入访问口令。
- 手机访问新地址：扫重新生成的 mobile_qr.png；旧二维码/书签（:8000）失效。
- 以后若再改端口，按上表清单同步；新增端口相关代码时以 8765 为准（或统一走配置）。
