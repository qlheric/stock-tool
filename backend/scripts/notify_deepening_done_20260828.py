# -*- coding: utf-8 -*-
"""五项深化完成微信通知"""
import sys

sys.stdout.reconfigure(encoding="utf-8")

msg = (
    "🧠 终极进化五项深化全部完成上线 ✅\n"
    "——————————————\n"
    "① L2=达标板块组合汇总：终极策略建议现展示板块×策略达标组合+建仓档位\n"
    "② Optuna 贝叶斯参数进化：替换网格搜索，10秒完成，找到精细参数\n"
    "   （超跌RSI 30→23 胜率46.8%；回踩距 0.03→0.0276 胜率54.6%）\n"
    "③ empyrical 绩效核验：达标策略加 夏普/回撤/年化 多维验证\n"
    "④ pandas-ta 指标换库：MA/EMA/BOLL/MACD/OBV，600519全指标0差值验证无回归\n"
    "   （KDJ/RSI/ATR 保留通达信口径自实现）\n"
    "⑤ 建仓真实胜率验证闭环：建议建仓后真实1/3/5日胜率（如 morning 47.5/53.3/55%）\n"
    "——————————————\n"
    "所有改动已重启上线并 API 验证。记录已归档 knowledge/decisions/2026-08-28-ultimate-evolution-deepening.md\n"
    "明日待办照旧（09:15 自动提醒）。"
)

from app.services.weixin_service import push_weixin
from app.services.push_service import push_message

r1 = push_weixin(msg)
print("weixin:", r1)
try:
    r2 = push_message("终极进化五项深化完成", msg)
    print("pushplus:", r2)
except Exception as e:
    print("pushplus err:", e)
