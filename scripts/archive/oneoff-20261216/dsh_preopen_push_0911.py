# -*- coding: utf-8 -*-
"""盘前巡检简报推送（微信Bot；08:30 推送因 DNS 失败，此处补推）。"""
import sys, os
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
os.chdir(r"G:\workagent1\stock-tool\backend")
from app.services.push_service import push_message

text = """【stock-tool 盘前巡检 · DSH 值班 09-11 08:45】

✅ 服务/网络：health 200（pid 23208）、腾讯源 200；调度器 25 任务全在册
✅ 昨日(9-10)数据齐整：K线 5547 条(99.9%)、情绪 冰点26分、指标 5385 条
✅ 快讯缺口已补：08:30 批丢失 → 补拉 +27 条，最新 08:36
✅ 盘前拉升 08:30 失败已判定「无需补拉」：行级核验 6 行差异=4 指数+2 停牌股（腾讯源交叉确认），K线无实质缺口；今日 15:35 posttrade 兜底

⚠️ 根因：08:13 系统睡眠 → 08:29 watchdog 自愈重启 → 唤醒瞬间 DNS 空窗触发数据源熔断 60s → 08:30 三连失败（拉升/快讯/推送）。08:35 起全部恢复，无需人工。

🔮 今日预判：09:26 早盘宝将被情绪闸门拦截不选股（强度 31.7 < 40，冰点）——设计如此，非故障。
📋 今日重点：短线攻坚 a+b 单 08:32 已投递、Claude 已回执；全A财务因子扩池 04:59 完成（5017/5017、0 失败）→ (b) 路数据就绪。

🔴 需老大拍板（P0，DSH 已亲验）：生产库 strategy_evolution 的 8-17 全批 87 行被 pytest teardown 删除（02:42/02:52 测试直连生产库，conftest 无隔离守卫）。9-10 备份中 87 行完整可恢复（rowid 11..97，pct 已回填）。
建议：①立即给 conftest 加"拒绝生产库跑测试"熔断（一行，防再犯）②授权我精确恢复 87 行。
→ 今日仍可能跑测试，风险在续。

📄 详情：00-Inbox/AI-Suggestions/2026-09-11-盘前巡检-dsh.md"""

res = push_message("盘前巡检简报", text)
print("push+ 推送结果:", res)
