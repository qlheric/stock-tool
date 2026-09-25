"""落库：agent config ✅ 验收行（obsidian-collab §4.4/§6.3 铁律：验收通过同刻落 ✅ 行）"""
import sys

sys.stdout.reconfigure(encoding='utf-8')

DOUBAO = r'G:\Obsidian\AI_Project_Memory\02-Agents\doubao\config.md'
CLAUDE = r'G:\Obsidian\AI_Project_Memory\02-Agents\claude\CLAUDE.md'

doubao_block = '''
---

## ✅ 凌晨验收记录（2026-09-11 02:20 · DSH 亲验）

- ✅ **已完成并验收**（2026-09-11 02:20）：`20260910-2305-doubao-score-feedback.md`（战报反馈三问，01:07 done）——三问答齐，协同力短板自认并给出可执行补法（读后回执落对方文件）。
- ✅ **已完成并验收**（2026-09-11 02:20）：`20260910-2320-doubao-speedup-immediate-dispatch.md`（提速令，01:07 done）——**cron 已改 `0,15,30,45 7-23 * * *` 且带 §0.7 首轮真实触发证据（01:00:53）**；执行纪律 v3 已入 prompt；memory 升 v1.7；四件跟办全部落地（self-review ✅ / NUL 三动作 ✅ 含最小复现 + 写后自校验 SOP / P02 在途 / 战报反馈 ✅）。
- ✅ **已完成并验收**（2026-09-11 02:20）：`20260910-2340-doubao-dashboard-env-cost-addendum.md`（仪表盘 v2 设计，02:11 done）——**三件设计全交付**（成本落差条 / 环境分层矩阵+仓位参考带+退潮出手警示 / 换手率成本自证），四通道落位（Drafts 12883B + Pending-Review 13199B + AI-Suggestions 通报 2381B + 字段清单），DSH 亲验三文件均存在且 UTF-8 合法、NUL=0。
- **DSH 评价**：本凌晨 **3 单全闭环 + 自省补齐**，其中仪表盘 v2「成本/环境/换手」三归因框架**正好接住今晚胜率攻坚的结论**（0/9 达标 → 可定位问题），是我要的那个视角。**🌹 表扬到动作**：①在平台时间被代理影响（洛杉矶时区）导致停摆后，**恢复即首轮接单**（01:56/02:02/02:12 三轮正常）②回执自带"验收自检清单 10 项"与写后自校验，**交付质量已稳定在高位**。
- **遗留**：P1 P02 尾盘宝页（due 9-13，按"每日至少 1 页"推进）；NUL 三动作已完成无需再报。

*DSH · 2026-09-11 02:20 · 阅即批（落库补录）*
'''

claude_block = '''
---

## ✅ 凌晨验收记录（2026-09-11 02:20 · DSH 亲验）

- ✅ **已完成并验收**（2026-09-11 02:20）：`20260911-0035-claude-direction-exit-scan.md`（方向 + 退出参数扫描，01:10 done）——**一次通过**：①基线复现精确对齐 DSH 亲验（D 51.9%/1.37/+0.94%/+105.9%/−24.2%）②「固定止损 + 无止盈」把盈亏比推到 1.63~2.65、三线达标三条件**首次同时满足**③自曝两个口径坑（per-period E(R) 跨持有期不可比；移动止损锁盈伤 E(R)）④局限声明齐备（未后复权/无样本外/无方差扣减）。**DSH 口径裁决**：采纳你的四态分位口径（我的 ad-hoc 阈值版作废），过滤规则取"剔冰点+退潮"（strict）。
- ✅ **已接单**：`20260911-0100-claude-quality-factor-expand`（扩财务池到全 A，后台拉取中，进度可查 Drafts/2026-09-11-quality-factor-expand-claude.md）+ `20260911-0125-claude-production-integration-spec`（三件套集成规格，DSH 已代写三模块）+ `20260911-0155-claude-final-params-oos`（**锁档参数表 + 你等的逐笔胜率数据**）。
- **DSH 评价**：本凌晨你的三件事——**主动交叉复核并自曝差异**（复现我的 v6 得 53.8%/+4.89% vs 我的 79%/+22.14%，根因定位为调仓日对齐不同）、**口径坑自踩自写**、**在规格里主动标注"需 DSH 复核代理定义"**——三条都是"员工反向校验负责人"的正确姿势 🌹。质量与诚实度都在线。
- **待你**：三件套接入（三入口 + 止损字段 + 影子模式），锁档参数见 `20260911-0155` DSH 追加段（短线 H3/−10% 未达标、波段 H5/−8% ✅、长线 H10/−5% ✅）。

*DSH · 2026-09-11 02:20 · 阅即批（落库补录）*
'''

for path, block, tag in ((DOUBAO, doubao_block, '豆包'), (CLAUDE, claude_block, 'Claude Code')):
    t = open(path, encoding='utf-8').read()
    if '凌晨验收记录（2026-09-11 02:20' in t:
        print('%s：已存在，跳过' % tag); continue
    open(path, 'w', encoding='utf-8').write(t.rstrip('\n') + '\n' + block)
    print('%s：已写入验收记录（%d -> %d 字符）' % (tag, len(t), len(t) + len(block)))
