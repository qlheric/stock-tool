---
date: 2026-08-27
tags: [board, 行业映射, 空值, market, 东财F10, 排障]
summary: 补齐 StockBoard 行业缺口时发现新上市/北交所股 StockBasic.market 为空，东财 F10 的 SECUCODE 后缀被默认成 SZ 导致查空（101 只几乎全失败）。已修为按代码前缀推断市场（_infer_market：6→SH、0/3→SZ、其余含920→BJ）。
status: 已修复
related: [screener-industry-empty]
---

# 板块补齐失败：market 为空 → F10 后缀误判 SZ

## 现象
`backfill_board_em()` 用东财 datacenter F10 补齐 StockBoard 缺口时，101 只**几乎全失败**（首次 1/101）。诊断脚本显示活跃股 5550、有分类 5449、缺口 101（以 603/605/688/920 为主）。

## 排查
- 单只调用 `_em_f10_industry('601155','SH')` 成功（→「房地产业-房地产业」），说明接口本身可用。
- 批量版（`backfill_board_em` / 1.5s 慢速版）仍全失败 → 排除「限流」。
- 抽查 DB：601155/688836/920006/603029/605098 的 `StockBasic.market` **全为 ''**。
- **根因**：`_em_f10_industry` 的 `suffix = (market or "SZ").upper()`，market 为空时默认 SZ；于是 601155 被拼成 `601155.SZ`（实为 SH）、920006 拼成 `920006.SZ`（实为 BJ）等，代码错 → 东财查空返回 None → 记为失败。

## 修复（已做，2026-08-27）
在 `board_service.py` 新增 `_infer_market(symbol)`：按代码前缀推断交易所后缀（`6`→SH；`0`/`3`→SZ；其余 `4`/`8`/`9` 含 920 北交所→BJ）。
- `_em_f10_industry` 的 suffix 改为 `(market or _infer_market(symbol)).upper()`。
- `backfill_board_em` 调用处显式传 `stock.market or _infer_market(stock.symbol)`。
- 验证：601155→SH / 688836→SH / 920006→BJ / 000001→SZ / 300750→SZ；空 market 取行业全部成功（601155→房地产业 / 688836→制造业-通用设备制造业 / 920006→制造业-铁路、船舶、航空航天和其他运输设备制造业）。
- 自包含脚本补齐 **100/100 成功**，StockBoard 覆盖率 5550/5550、缺口 0，行业数 147→156。

## 影响 / 遗留
- 仅数据层修复：无 schema 变更，未重启服务（`backfill_board_em` 为手动维护函数，下次调用即生效）。
- 补齐的 101 只用了**东财 F10（证监会行业）**口径，与原有新浪/巨潮略混用（表内本已混合），功能无影响。
- 建议：后续 `stock_list_refresh` 拉起新股时同步回填 `StockBasic.market`，从源头避免再踩。

## 关联
- `troubleshooting/2026-08-26-screener-industry-empty.md`（此前 StockBoard 口径统一 + 双核口径遗留）
- `briefs/b18_two_level_evolution.md` Phase 0（概念板块映射 / 统一行业口径）
