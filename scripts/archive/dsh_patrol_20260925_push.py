"""盘前巡检（2026-09-25 补跑）— 简报推送。

渠道：app.services.push_service.push_message（PushPlus / 企微 / ServerChan / WxPusher 多渠道路由）。
仅推送，不改库、不写盘。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.push_service import push_message  # noqa: E402

TITLE = "【补跑】盘前巡检 2026-09-25（周五·中秋休市 非交易日）"

BODY = """【断网窗口后补跑 · 连带口径更正第 4 次】

一、巡检性质
本机/网络 2026-09-25 00:44:11 → 16:03:05 离线 918.9 分钟，08:35 班次没能起跑，网络恢复后由 timer 引擎补偿触发（实际 16:03:04 起跑）。
派单 Run Context 写的「今日 2026-09-21（周一）08:35 空跑 failed」与本机账本不符：今日是 09-25（周五），且今日 08:35 是「没跑」不是「failed」（无任何 failed 记录）；那句 failed 是 09-21 的模型侧旧账且当时已自动重跑成功。该段系常驻写在 job adb5d4ed 的 prompt 末尾 —— 已连续第 4 个班次误标（修法 30 秒，属授权外，只报不动）。

二、服务与网络（全绿）
health 200（db ok）· qt.gtimg.cn 200 · 哨兵已回 net=UP。上轮那条「交互用户代理链断」本轮实测已消失（ProxyEnable=0、7897 未监听）。

三、数据完整性（上一交易日 09-24）
kline_daily / emotion_daily / indicator_daily MAX 全部 = 2026-09-24 ✔；news_flash MAX = 09-25 15:58，今日逐时 00–15 全覆盖无死时段 ⇒ 未触发人工补拉。
今日 09-25 为非交易日（三条独立读数：行情快照时点/日K末条/服务日志自报）。

四、本轮抓出并已回补（同族第 5 次）
futures_daily 整日缺 09-24 + 4 个现货指数（000016/000300/000852/000905.SH）缺 09-24 bar。
成因：09-24 15:35 那轮撞上「源未发布」，日志自报「股指期货入库完成：共 0 条」，此后全天再无第二次机会。
本轮新增硬判据：09-24 次日即中秋休市 ⇒ 不人工补就是永久缺一天（09-28 只拉当日窗）。
处置：scripts.fetch_futures --days 30（幂等 upsert）⇒ 补后 futures_daily 09-24 = 4 行 basis 4/4 非空，kline_daily 09-24 = 5,559（补前 5,555）。

五、待办
台账真源判据 PASS（0 issue + 两份 schedule.md SHA256 相同）。
今日到期 0 项；逾期 3 项 = E2（4 天）/ E6（4 天）/ D1（3 天）。
今日 09:15 due_reminder 因离线漏跑且未补（今日未推逾期提醒，信息由本件承载，不重复推送）。
Tasks.md 协作快照滞后：09-23 起三天零增量节。

六、给老大的两个待拍
① 期货/指数腿机制修（建议挂进 20:00 兜底链 + 纳入完整度闸门计量域）—— 不改则每个交易日都要人工捞，遇连休变永久缺口。
② job adb5d4ed 的 prompt 尾部常驻「Run Context」段 —— 建议删除（30 秒）。

P0 = 0 / P1 = 0 / 口径类 1 / 机制类 1 / 观察 3。
全文：00-Inbox/AI-Suggestions/2026-09-25-盘前巡检-dsh.md
"""


def main() -> None:
    res = push_message(TITLE, BODY)
    print("push_message ->", res)


if __name__ == "__main__":
    main()
