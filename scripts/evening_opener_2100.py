# -*- coding: utf-8 -*-
"""21:00 微信复盘开场（对话启动，非单向简报）。"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.push_service import push_message

today = dt.date.today().isoformat()
text = (
    f"🌙 老大，21:00 复盘时间到。今晚材料已备好：\n"
    f"· 今日战果：Claude 任务15/16/14 三连验收，豆包三连交付，wb 评分器 v2.2 上线，DSH 达标线写死\n"
    f"· 学习：开源侦察 40+ 项，7 仓库已克隆（vibe-astock 情绪周期指标最优先）\n"
    f"· DSH 主动意见：9-07 后立即开回放参数进化试点（数据版已备）\n\n"
    f"您请讲——今晚聊什么，聊完我 22:00 前整理成部署计划。"
)
res = push_message("21:00 复盘开场", text)
print("opener push+ =", res)
