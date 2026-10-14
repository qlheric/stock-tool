# -*- coding: utf-8 -*-
"""晚间核查简报推送（PushPlus）"""
import sys
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
from app.services.push_service import push_message

title = "晚间数据核查 10-14 全正常"
content = (
    "【10-14 晚间核查】✅ 全正常、无需补数\n"
    "· 进化 round30 已落库（20:38，环境震荡，权重变更 8）\n"
    "· 情绪 冰点16.0（涨918/跌4213）｜指标5541｜K线5563\n"
    "· morning_pick.created_at 写入链通（10/10）\n"
    "· 回填 全表3074（1d2615/3d2389/5d2168），较基线健康增长\n"
    "⚠️ 明日早盘宝大概率因冰点闸门零入选（真实大跌，非故障）"
)
r = push_message(title, content)
print("push result:", r)
