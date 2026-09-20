---
date: 2026-08-28
tags: [数据源失败, 大盘总览, 乐咕, 新浪, 容错, 降级, 排障]
summary: 主页"大盘总览"显示"数据源失败"根因：乐咕 stock_market_activity_legu 盘中返回 "No tables found"（已知外源时序问题），而 market_service._get_market_activity 无兜底（emotion 有），3次重试全败后接口抛 502"数据源失败"；新浪指数接口今晨也间歇性慢（7-9s）加重超时。修复：乐咕失败降级空 breadth（温度计中性值）+ 新浪失败用过期缓存 get_stale 兜底。
related: [legu-activity]
---

# 主页"数据源失败"排障（2026-08-28）

## 现象
用户反馈"项目显示数据源失败"。定位为主页大盘总览 `/api/v1/market/overview` 返回 `502 {"msg":"数据源失败: No tables found"}` 或浏览器超时。

## 根因（三层）
1. **直接根因**：`market_service._get_market_activity()` 调乐咕 `ak.stock_market_activity_legu()`，**盘中时段返回 "No tables found"**（乐咕外源盘中未就绪，收盘后正常——与 troubleshooting/2026-08-26-legu-activity.md 同一外源时序问题）。emotion 的 `_get_activity` 有 try/except 兜底返回 {}，但 **market_service 没有兜底**，@retry 3 次全败（2s/4s 退避）后抛异常 → 路由返回 502"数据源失败"。
2. **加重**：新浪指数实时 `stock_zh_index_spot_sina()` 今晨间歇性慢（7-9s，接口内部顺序拉 8 页），使 overview 总耗时 25-40s → 浏览器超时。
3. **放大**：交易时段 `realtime_ttl()`=15s，每次刷新页面都重新触发外部拉取，慢窗口期内反复报错。

## 修复（2026-08-28 已上线）
- `market_service._get_market_activity`：去掉 @retry，函数内 try/except，失败 log warning + 返回 {}（对齐 emotion 兜底模式）；breadth 默认 0 → 温度计用中性值（涨跌家数比 0.5/涨停跌停 50/活跃度 0）继续出数。
- `get_overview`：新浪指数获取失败 → `cache.get_stale("market:overview")` 降级返回上次成功缓存（stale-while-revalidate），无缓存才抛。
- `cache.py` 新增 `get_stale(key)`（过期不删除、返回旧值）。
- 已验证：乐咕盘中失败时 overview 6.3s 返回 `code:0`（指数正常、温度中性 49.0 震荡市）；重启服务后线上生效。

## 增强（2026-08-28 10:15 上线，v2：涨跌分布盘中也有真实数据）
- **乐咕盘中必然 "No tables found"（外源未就绪）**，v1 兜底是空 breadth（页面上涨跌分布全 0，观感像"没更新"）。
- v2：`_get_market_activity` 改为——**盘中（9:15-15:05）直接用腾讯全市场快照统计**（`_activity_from_spot`，`ak.stock_zh_a_spot_tx` 27页 ~10s，新浪兜底），口径与早盘宝 `_auction_signal` 一致（涨跌 ±0.5% / 涨停跌停 ±9.8% 近似，20cm 板不精确）；非交易时段乐咕优先，失败才降级快照。
- **独立 90s 缓存**（`cache["market:activity_spot"]`）防每次刷新都拉全市场；乐咕的"活跃度"0-100 指标快照无对应，降级时 activity=0（温度计该维度弱化，可接受）。
- 线上验证：up=2281 down=1337 flat=1925 lu=64 ld=3 stat='10:15'，温度 53.9 震荡市。

## 验证（重启后）
- `/api/v1/market/overview` → `code:0`，6.5s，指数正常，无"数据源失败"。
- 乐咕涨跌家数在盘中仍可能为 0（外源未就绪），**属预期降级**；收盘后 15:00+ 恢复正常，复盘（20:15 落库）不受影响。

## 诊断辅助信息
- 服务日志：文件日志正常（`logs/data-20260828.log` 等按天写满），控制台输出被 watchdog 重定向进 `logs/watchdog.log`（stdout=f），排查时两个都看。
- 修复验证脚本：`backend/scripts/verify_overview_fix_20260828.py`。

---
> ⚠️ **原始日志缺失留痕（2026-09-12 DSH 立）**：本文正文引用的日志文件 **data-20260828.log** 已于 2026-09-12 被 DSH 的日志清理脚本（`rotate_logs.py` 初版按「保留最新 21 个」直接删除）**误删**，**无副本、不可恢复**。
> 本文的分析结论**基于当时实读**，不受影响；但**该原始证据此后不可再核**。相关摘录可在 `00-Inbox/AI-Suggestions/` 当日巡检简报与本文正文引用处找到。
> 整改：清理脚本已改为「**只归档不删除** + **被知识库引用即保护**」，并立 `AGENTS.md` 第 12 条「删除类操作三条铁律」。
