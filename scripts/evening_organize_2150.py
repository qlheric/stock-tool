# -*- coding: utf-8 -*-
"""21:50 谈话后整理：基于今日事实 + 微信对话回流记录，落整理草稿，推微信确认。"""
import datetime as dt
import glob
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.push_service import push_message

today = dt.date.today().isoformat()

# 找 21:00 后微信对话可能回流的记录（Bot 侧会写记忆库）
candidates = []
for pat in [
    r"G:\Obsidian\AI_Project_Memory\04-Sessions\2026-09\*2026-09-02*",
    r"G:\Obsidian\AI_Project_Memory\00-Inbox\**\*2026-09-02*",
    r"G:\Obsidian\AI_Project_Memory\04-Sessions\2026-09\*talk*",
]:
    candidates.extend(glob.glob(pat, recursive=True))
recent = [
    p for p in set(candidates)
    if os.path.getmtime(p) > dt.datetime(2026, 9, 2, 21, 0).timestamp()
]

lines = [
    f"# 2026-09-02 谈话后整理（草稿，明早 DSH 定稿）",
    "",
    "> 21:50 自动整理：今日事实 + 微信对话回流记录。",
    "",
    "## 今日事实（21:00 前已定）",
    "- Claude 任务15/16/14 三连验收（1a5b78f/0f8820e/7d393d6）；任务13 待 9-08。",
    "- 豆包三连交付（故障态设计/76品牌库/对照评审）全部验收；配活上限=一天一重活。",
    "- wb 评分器 v2.2 上线（22:00 战报首秀）；Claude 技能弹药库入口已入团队清单。",
    "- DSH：三线达标线写死（23c4d02）+ E2E 亲跑 4/4；开源侦察 40+ 项，7 仓库克隆至 G:\\workagent1\\study。",
    "- 9-07 部署六件套就绪（E1 三件+任务15+任务16+E2E）。",
    "",
    "## DSH 主动意见（待老大拍板）",
    "- 9-07 部署后立即开「回放参数进化试点」：pullback 训练段 435 样本、测试段盈亏比 1.97、E(R)+2.35%。",
    "",
    "## 微信对话回流记录",
]
if recent:
    for p in recent:
        lines.append(f"- 记录文件：`{p}`（21:00 后更新，明早精读纳入定稿）")
else:
    lines.append("- 暂未检测到 Bot 侧回流记录——明早与老大当面核对微信谈话要点。")

lines += [
    "",
    "## 明早定稿动作",
    "- 消化微信谈话要点 → 更新部署/派单（若有）",
    "- 22:00 战报复核结果汇报",
    "- 9-07 前最后检查清单",
]
out = rf"G:\Obsidian\AI_Project_Memory\04-Sessions\2026-09\2026-09-02-talk-organize-draft.md"
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

push_message("复盘整理已落库",
    f"📝 整理已落库（22:00 前）：{out}\n"
    f"今日六件套待 9-07；DSH 主动意见已列。明早我向您汇报定稿 + 22:00 战报复核。老大晚安 🌙"
)
print("organize done")
