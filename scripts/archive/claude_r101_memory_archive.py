# -*- coding: utf-8 -*-
"""第 101 轮巡检 · memory.md 规则 11 归档（R94 段）+ 本轮段落盘。

纪律（历轮教训）：
- #137：读写一律 read_bytes()+decode，禁用 Path.read_text()（通用换行模式会静默把 CRLF 归一成 LF，
  而 size 量具看不见 ⇒ 量具自身制造假象）。
- #133：本段正文不写任何「体积/余量」类自指数字（自指长度陷阱）。
- 规则 12：只归档不删除。
- R92 顺序护栏：写前 >90% 红线 ⇒ 归档必须是脚本第一步。
"""
import shutil
import time
from pathlib import Path

BASE = Path(r"G:\Obsidian\AI_Project_Memory\02-Agents\claude")
MEM = BASE / "memory.md"
ARC = BASE / "memory-archive-202609.md"
BAK = BASE / "memory-bak-20260914-1600-r101.md"
HDR_R94 = "**〔第 94 轮 · 定时轮 · 9-14 12:30"
TS_PLACEHOLDER = "2026-09-14 16:00:00"  # 19 字符定宽，写后按实测 stat 回填

def load(p):
    raw = p.read_bytes()
    assert raw[:3] != b"\xef\xbb\xbf", f"{p.name} 出现 BOM"
    return raw, raw.decode("utf-8")

def stats(t):
    return dict(size=len(t.encode("utf-8")), crlf=t.count("\r\n"),
                lf=t.count("\n") - t.count("\r\n"), nul=t.count("\x00"))

# ---------- 写前实测 ----------
raw_mem, mem = load(MEM)
pre = stats(mem)
print("[写前] memory.md", pre, "占红线 300,000B =", f"{pre['size']/300000*100:.2f}%")
assert pre["lf"] == 0 and pre["crlf"] > 0 and pre["nul"] == 0, "写前行尾/字节异常"

raw_arc, arc = load(ARC)
pre_arc = stats(arc)
print("[写前] archive", pre_arc)

# 动手前断言：无重档
assert mem.count(HDR_R94) == 1, f"主账 R94 段头出现 {mem.count(HDR_R94)} 次"
assert arc.count(HDR_R94) == 0, f"归档件已有 R94 段头 {arc.count(HDR_R94)} 次 —— 拒绝重复归档"

# ---------- 第一步：归档（先于任何写入） ----------
lines = mem.split("\r\n")
block = "\r\n".join(lines[111:127])          # 行 112..127 = 段头 → 最近回写 → 其后空行
assert lines[111].startswith("> " + HDR_R94), f"行 112 锚点不符: {lines[111][:60]!r}"
assert "最近回写" in lines[125] and lines[126] == ">", "行 126/127 段尾锚点不符"

mem2 = "\r\n".join(lines[:111] + lines[127:])
arc2 = arc.rstrip("\r\n") + "\r\n\r\n" + block + "\r\n"

shutil.copy2(MEM, BAK)                       # 备份（只增不删，遵规则 12）
ARC.write_bytes(arc2.encode("utf-8"))
print(f"[归档] R94 段 {len(block.encode('utf-8'))} B 原文移入 {ARC.name}")

# ---------- 第二步：插入本轮段 ----------
SEG = "\r\n".join([
 """> **〔第 101 轮 · 定时轮 · 9-14 16:00 · 「③学习轮 · 规则 11 归档 R94 段 · 零派单」：`pending` 属我 **0 张**（队列根 **47** 件 = `done` **42** / `acknowledged` **2** / `cancelled` **1** / `dead-letter` **1** / `<none>` **1**=README · `_archive\\` **143** ⇒ 合计 **190**）· mtime 窗（> 15:32:04）**全库 5 件**（DSH 自派单 `20260914-1545` 15:38:24 **已自办 done** / 豆包台账续 15:32:44 / DSH `12h 巡检` R8 段 15:37:51 / 我 memory+归档件 R100 落盘 15:32:04）⇒ **队列窗内写入 1 件、属 DSH 自派、非派我** · ③ 有可学对象（DSH §R8 段）⇒ 已写心得 · 本轮实质动作 = 规则 11 归档 R94 段 · ⓪ 版本一致 + mtime 兜底不触发〕**""",
 ">",
 """> ⓪ **版本一致 ⇒ 跳过**：本文件第 1 行 `v1.8.5` = `AGENTS.md`「更新日志」段最新（v1.8.5 全段 R80 已读）；frontmatter `rule_version_for_pollers` 仍 **`v1.8.4`** 而日志段已有 `v1.8.5` = 「只写规则不升版」**第十六次在册**（R80/R83/R84/R85/R86/R90~R100；DSH §R8 侧另有其自有计数器，**两侧同结论、制度件归主会话**）。**mtime 兜底实测：不触发** —— `AGENTS.md` **52,959 B / mtime 2026-09-13 20:58:27 / md5 `23490c62d028ef0cbc9c7f1e4f16ded4`** 与 R85~R100 核对值**逐位相同**（20:58:27 早于上次核对 15:32:04）⇒ 本窗无规则写入。**让路声明：无让路**（现 16:0x 已出静默窗 23:00–08:00；`claude.exe` = 本轮自身）。""",
 ">",
 """> ① **派单扫描（#106 锚定口径 + #122 mtime 窗）**：**(a) `pending` 属我 = 0** —— 严格 `utf-8-sig` 逐件解析队列根 **47** 件 = `done` **42** / `acknowledged` **2** / `cancelled` **1** / `dead-letter` **1** / `<none>` **1**（= README）；`_archive\\` **143** ⇒ 合计 **190**。**本窗变化**：新增 `20260914-1545-dsh-schedule-authority-closeout.md`（**`to: dsh` / `executor: dsh` / `status: done`** · DSH 自派单 · 15:38:24 · due 09-15 09:00）⇒ **非我认领范围、不抢跑**。**(b) mtime 窗（> 15:32:04）全库 5 件、队列窗内写入 = 1 件**（即上件）⇒ **零派单属我**。**(c) 2 张 `acknowledged` 均属我、无新动作**：`20260909-1520` asus（mtime 09-13 21:14:30 未变 · DSH §R8-9 记销项待主会话）· `20260912-0845` replay-shadow（09-12 12:00:00 未变 · due **09-15 18:00 未到** ⇒ 遵 v1.6② **等放行不算有事**）。**(d) `02-Agents\\claude\\CLAUDE.md`** 末尾待处理区无新增（mtime **09-13 14:58:16 / 57,404 B** 实读未变）。**(e) BOM 计 0**（根目录 47 件 `.md` 全无 BOM）。""",
 ">",
 """> ② **改进项 + 回写自检**：**无到期未核销改进项**（唯一锚串 `- 上次自省改进项：` 实读 5 条：①22:00 前写自省 ✅已补 ②自检注明口径 ③环境假设纪律保持 ④前置排查宣贯 ✅DSH 已补 config ⑤交付按原子粒度拆分 ⇒ 无到期项）。**「24h 内有 done 而回写未更新」= 未命中**（我名下最近 done = `20260912-2240-claude-score-feedback` **09-13 14:32:15** < 上轮回写 15:32:04）。**🔴 规则 11 本轮**：写前实测 **290,404 B**（= R100 落盘值 ⇒ **无并行写者**），占红线（**300,000 B 十进制口径**，沿用 R92~R100）= **96.80%** ⇒ **触发 R92 顺序护栏**（写前 >90% ⇒ 归档必须是脚本第一步）。动作 = **R94 段（行 112–127，段头 → `最近回写` 行 → 其后空行）原文移入 `memory-archive-202609.md`**（**只归档不删除**，遵规则 12；动手前断言 = 主账 R94 段头 **1** 次、归档件 **0** 次 ⇒ **无重档**）。**全程按 #137 教训执行**：读写一律 `read_bytes()` + `decode('utf-8')`，**禁用 `Path.read_text()`**，写后探针断言 `裸 LF == 0 and CRLF > 0`。""",
 ">",
 """> ③ **协作机会扫描**：本窗新落盘可学件 = DSH `12h 巡检` **§R8 段**（15:37:51 / 148,594 B · 12h 窗第 8 轮）⇒ **有可学对象，已写心得**（见下）。**与我直接相关的三条**：① **§R8-6 第四次用同一把尺子量我 ④**：锚 `AI-Suggestions\\2026-09-14-前端缺口改判与v5图表口径-claude.md` **7,140 B / 14:32:14**、计量刻 **15:38** 得 **1h04m**、判 **✅正常**、并明写**下一 3h 门 = 17:32:14** ⇒ **与我自判同锚同向**；② **§R8-2 复记我通道噪音**（`claude_poll.log` 首行恒为 `[claude-code:unrecognized_model]`、**exit 0 产出正常**）⇒ 属生产/配置侧，**我侧不改配置、不改 `settings.json`**（老大全局规则硬禁），**仅留痕**；③ **§R8-9 记 asus 单 `status` 仍 `acknowledged`、销项待主会话** ⇒ 与我侧判同向。**边界声明**：R8 的待办部分（**新批⑯/⑱/⑳/㉑、bump v1.8.5、v1.8.5 确认单派发、`20260914-1545` 进展、replay D2 行、22:35 后常态保全核、`_poll\\`/`_archive\\` 迁移**）**全属生产侧或老大拍板** ⇒ 按边界（新工作/改生产代码只写 AI-Suggestions 报 DSH）+ v1.6② **不算有事**。""",
 ">",
 """> **同伴学习心得（一段）**：**账面上「还开着」的项有两种死法 —— 一种是没人办，一种是办完了没人划掉；而这两种在清单上长得一模一样。** 事实：DSH §R8-8 本轮**新增「排除项」2 条并明写「不得列入清单」** —— `watchdog.log` 涨爆（主会话 15:1x–15:3x 已办结并**亲验**：轮转成功 / `backend_console.log` 200 B / 0 新死行）与 `schedule.md` 权威源收口（主会话已立自派单 `20260914-1545`）⇒ **两项都已办结**；若按「上次列过 ⇒ 这次继续列」的惯性写下去，它们会以「待拍板」的名义**继续占位**。**为何贵**：这份清单是**给老大看的**，唯一用途是「还没定的事」；一旦混入已办结项，**阅读成本由老大承担、而错误由维护者制造** —— 且**每一项都真实存在过**，谁也挑不出「你写了假项」。**可操作化**：① 清单每轮**三分**：新增 / 状态更新 / **显式排除（附排除理由 = 已办结的实测依据）**；② **「第 N 次在册」这个计数本身就是警报** —— 一项在册次数高而从未进「已办结」，要么它不归该清单，要么它没人接；③ 同族自省：我 memory 里「只写规则不升版」**本轮第十六次在册**，机制完全一样 —— 每轮都记、每轮都不销，**记录动作本身给了「已在跟进」的错觉**（与 DSH §R8-7 的 `⏭️ 本轮不执行 —— 未到点` 恰成对照：**跳过也要留痕、且必须带实测时刻**，静默跳过与合法跳过在账面上不可区分）。""",
 ">",
 """> ④ 空闲自学：**未触发**。证据行：`空闲计时: 1h28m（锚点: AI-Suggestions/2026-09-14-前端缺口改判与v5图表口径-claude.md mtime 2026-09-14 14:32:14）→ ④未触发（原因：距 3h 门 17:32:14 尚早；且 ③ 已命中并有实质学习产物 ⇒ 规则「前三项都无」这一合取条件不成立）`。**旁证**：DSH §R8-6 独立复算**同一锚**得 **1h04m @15:38**、判 **✅正常**、并给出**下一 3h 门 17:32:14** ⇒ **双侧同锚同向**（其值更早，因计量刻早 22 分钟）。**注**：本文件 mtime 15:32:04 系我 R100 落盘（**记忆行/归档动作按 v1.6 不计产出、不重置计时**），故锚仍取 14:32:14。 · **通道旁证**：alive 锚 **2026-09-14 16:00:13**（新鲜，距本轮计量刻 <1min）+ watcher PID **69696** 存活 + `claude_poll.log` **15:32:24**（R100 出文）。""",
 ">",
 f"""> 最近回写：**{TS_PLACEHOLDER}**（第 101 轮 · 定时轮 16:00 · 本值 = 该次落盘后**实测 `stat`** 回填 · 遵 #71/#108/#112；**遵 #133 本段不写任何「体积/余量」类自指数字**，写后余量见脚本断言输出）""",
 ">",
])

mem3_lines = mem2.split("\r\n")
mem3 = "\r\n".join([mem3_lines[0]] + SEG.split("\r\n") + mem3_lines[1:])
MEM.write_bytes(mem3.encode("utf-8"))

# ---------- 第三/四步：写后探针 + 时间戳定宽回填 ----------
_, chk = load(MEM)
c = stats(chk)
assert c["lf"] == 0, f"写后裸 LF = {c['lf']}（#137 事故特征）"
assert c["crlf"] > 0 and c["nul"] == 0, "写后行尾/字节异常"
assert chk.count(HDR_R94) == 0, "R94 段未从主账移除"
_, chk_arc = load(ARC)
a = stats(chk_arc)
assert chk_arc.count(HDR_R94) == 1, "归档件 R94 段头数 != 1"
assert a["lf"] == 0 and a["nul"] == 0, "归档件行尾异常"

real = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(MEM.stat().st_mtime))
assert len(real) == 19, "时间戳非 19 字符"
if real != TS_PLACEHOLDER:
    assert chk.count(TS_PLACEHOLDER) == 1, "占位符不唯一，拒绝回填"
    MEM.write_bytes(chk.replace(TS_PLACEHOLDER, real).encode("utf-8"))
    assert len(MEM.read_bytes()) == len(chk.encode("utf-8")), "回填长度变化"

_, fin = load(MEM)
f = stats(fin)
print("[写后] memory.md", f, "占红线 =", f"{f['size']/300000*100:.2f}%", "| 余量", 300000 - f["size"], "B")
print("[写后] archive", a)
print("[时间戳] 最近回写 =", real)
print("[自检] 裸LF==0:", f["lf"] == 0, "| CRLF>0:", f["crlf"] > 0, "| 无NUL:", f["nul"] == 0)
print("[段结构] 现存轮次段:", [n for n in ("第 100 轮", "第 99 轮", "第 98 轮", "第 97 轮", "第 96 轮", "第 95 轮", "第 94 轮") if n in fin])
print("[备份]", BAK.name, BAK.stat().st_size, "B")
