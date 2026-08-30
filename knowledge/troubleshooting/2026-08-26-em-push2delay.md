---
date: 2026-08-26
tags: [东财, push2delay, 概念板块, 数据源, 排障]
summary: 东财主域 push2 概念接口被IP风控断开(连续6次全败)；akshare 概念接口也失败。改用 push2delay(延迟行情服)稳定可用。已落地。
status: 已解决(push2delay)
---

# 东财概念接口不可用 → 改用 push2delay

## 现象
实现概念板块采集时，`push2.eastmoney.com` 的 clist 接口返回 `RemoteDisconnected`（连续 6 次全败）。akshare 的 `stock_board_concept_name_em/cons_em` 也失败（同源被封）。

## 排查
- `push2`（主域）：连 6 次 `RemoteDisconnected` —— IP 被持续风控。
- **`push2delay`（延迟行情服）**：✅ total=504，概念列表+成分股均稳定返回。
- `push2his`：也断开。
- 结论：不是代码问题，是**主域 push2 对当前 IP 风控**；`push2delay` 是备用稳定域（levistock 也用它，免费弱风控）。

## 修复/落地
- `concept_adapter.py` 用 `push2delay.eastmoney.com`（自实现 clist 直连），不依赖 akshare。
- 实测成功：概念板块 504、成分股（券商55/超导19）。

## 教训
- 东财接口换域名试 `push2delay`（延迟行情服）常可绕过主域风控。
- akshare 东财概念接口当前环境不可靠，勿依赖。
- 已记录到 stock-tool skill：概念板块数据源 = push2delay。
