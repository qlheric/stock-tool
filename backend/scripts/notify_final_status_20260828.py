# -*- coding: utf-8 -*-
"""最终状态微信通知（用户要求：无论有无问题都通知）"""
import sys

sys.stdout.reconfigure(encoding="utf-8")

msg = (
    "📋 stock-tool 8-28 晚间状态汇总\n"
    "——————————————\n"
    "✅ 复盘已恢复：8-28 复盘缓存已生成（10245B），前端可查看\n"
    "✅ 两级架构启动完成：Phase0-4 + 双核统一 + 早盘宝竞价子环境接入（均已验证上线）\n"
    "✅ 今日数据完整：K线 5545/5550，进化 round3 正常，21:00 daily_check 11分钟跑完\n"
    "✅ 服务健康：0 新 ERROR，内存正常，调度器正常\n"
    "——————————————\n"
    "📌 明天(8-29)待办（09:15 自动提醒）：\n"
    "· Phase4 按板块回放参数进化 + Phase5 pytest 回归\n"
    "· 行业精选补板块权重读取\n"
    "· 尾盘宝 tail_dim 独立进化 + 终极策略建仓真实胜率闭环\n"
    "· watchdog 调度器活性检查（防停摆）\n"
    "无其他新问题，晚安 🌙"
)

from app.services.weixin_service import push_weixin
from app.services.push_service import push_message

r1 = push_weixin(msg)
print("weixin:", r1)
try:
    r2 = push_message("stock-tool 8-28 晚间状态", msg)
    print("pushplus:", r2)
except Exception as e:
    print("pushplus err:", e)
