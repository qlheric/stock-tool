# -*- coding: utf-8 -*-
"""盘前巡检简报推送：先用 PushPlus/多渠道（push_service），并复核微信Bot通道状态。"""
import sys, os, json
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
os.chdir(r"G:\workagent1\stock-tool\backend")

from app.services.push_service import push_message, _pushplus
from app.core.config import settings

tok = settings.pushplus_token
print("PushPlus token 已配置:", bool(tok), "| 长度:", len(tok) if tok else 0)

title = "stock-tool 盘前巡检 09-11（DSH 值班）"
content = """✅ 服务/网络：health 200（pid 23208）、腾讯源 200；调度器 25 任务全在册
✅ 昨日(9-10)数据齐整：K线 5547 条(99.9%)、情绪 冰点26分、指标 5385 条
✅ 快讯 08:30 批缺口已补：+27 条，最新 08:36
✅ pretrade 08:30 失败判定「无需补拉」：6 行差异=4 指数+2 停牌股（腾讯源交叉确认），K线无实质缺口，今日 15:35 posttrade 兜底

⚠️ 根因：08:13 系统睡眠 → 08:29 watchdog 自愈重启 → 唤醒瞬间 DNS 空窗熔断 60s → 08:30 三连失败（拉升/快讯/推送）。08:35 起恢复，无需人工。
⚠️ 微信Bot 主动推送仍失败（ret=-2 prepare failed，context_token 过期，9-05 后无用户消息）→ 09:15 到期提醒/09:20 进化核验的微信通道请留意，给 Bot 发一条消息即可恢复。

🔮 今日预判：09:26 早盘宝将被情绪闸门拦截不选股（强度 31.7 < 40，冰点）——设计如此。
📋 今日重点：短线攻坚 a+b 单 08:32 已投递、Claude 已回执；全A财务因子扩池 04:59 完成（5017/5017、0 失败）→ (b) 路数据就绪。

🔴 需老大拍板（P0，DSH 已亲验）：生产库 strategy_evolution 的 8-17 全批 87 行被 pytest teardown 删除（02:42/02:52 测试直连生产库，conftest 无隔离守卫）。9-10 备份 87 行完整可恢复（rowid 11..97，pct 已回填）。建议①conftest 加"拒绝生产库跑测试"熔断 ②授权恢复 87 行。

📄 详情：00-Inbox/AI-Suggestions/2026-09-11-盘前巡检-dsh.md"""

r = push_message(title, content)
print("push_message 结果:", json.dumps(r, ensure_ascii=False))

# 单独复核 pushplus 明细（绕过 6h 去重的影响判断）
ok = _pushplus(title + "（通道自检）", "通道自检：DSH 盘前巡检推送链路验证。")
print("PushPlus 单独自检:", ok)
