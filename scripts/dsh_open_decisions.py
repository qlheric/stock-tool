# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""开放待拍台账（自刷新）—— 治「收件巡检」的一个结构性缺口。

## 缺口（2026-09-20 我实测出来）
`sweeper`（`3f3c3ad0`，DSH Inbox Sweeper）步骤 1 只扫 **「最近 40 分钟内新建/修改的递件」**，
步骤 4 从**新递件**里挑「需要老大拍板」的列进 ⑦ 待拍板清单。
⇒ **一条待拍只要没在自己那 40 分钟窗口内被扫到一次，就永远不会再被检出**（也就永远不会成为"跨轮遗留"）。
实测：`2026-09-20-口径三旋钮与q惰性-dsh.md` 里那条「口径文字 `q` 惰性」待拍（09:46 写就）
在 **12h 与 16h 两份巡检里零命中** —— 它就是这么漏掉的。

## 治法（不改 sweeper 的 prompt —— 那是一条 3,391 字单行，重打有改坏机制的风险）
本脚本**每轮重写**一份台账 `00-Inbox/AI-Suggestions/dsh-open-decisions.md`。
⇒ 它在 sweeper 每轮的 **40 分钟窗口内**，**必被步骤 1 扫到** ⇒ 台账里的待拍**每轮都被重新列入 ⑦**。
**零 prompt 改动、零新概念** —— 只是把"我漏掉的待拍"搬进它本来就会读的面。

## 检出规则（**2026-09-23 R376 校正** —— 原文写「只认段标题」，实测不成立，见下）

> 病根（r349 §二/§三 · DSH 09-21 已核实成立）：**自述与实现不符**。原自述说「只认段标题」，
> 实现却是 `OPEN_RE` 全文首命中 ⇒ 23 项里 5 项摘录起点落在**正文中段**。本轮**实现与自述同批改**。

扫 `00-Inbox/AI-Suggestions/*.md` 与 `00-Inbox/References/*.md`：
  · **收录**：正文**任意位置**含 `【待拍` ⇒ 候选（**宽度不动**，保持存量读数零回归）；
  · **摘录起点**：优先**段标题锚**（行首 ＋ 可选标题级别 ＋ 可选加粗包裹）；无锚 ⇒ 降级正文首命中并**声明**；
  · **自述否定**：命中所在**同一行**自述「不产生…待拍」/「待拍…零命中」⇒ 视为**正文提及**，不收录（2026-10-03 加 · 治 r388 假阳）；
  · **整件排除**：`销项` **标题行** 且 **位置晚于待拍段**（治「先销旧项、后加新待拍段」被静默吃掉）；
  · **段内终态**：待拍段**整段**（段边界 ＝ 下一个标题行／下一个待拍锚／EOF）含
    「已拍板/已销项/已裁决/老大已拍/已定案/closed/已闭环」之一 ⇒ 闭环。（2026-10-03 由"首 400 字"改为真实段边界）

## 三态分区（**2026-10-03 加** · 判据显式可核 · 实现 = `classify()` 单一来源）

原台账把三类**混计成一行**「当前开放待拍（N 项）」⇒ **「已批未施工」与「已失效」长期冒充「待老大决策」**
（实测 14 项里只有 7 项真待决策）。现改为**三态分区计数**。判据三条，**优先级 ③ > ② > ①**（更终态者优先）：

  · ① **待老大决策** `pending`：件内**无 DSH 批复段** **且** 待拍段**未引已归档脚本**（两者皆无）；
  · ② **已批未施工**（归 DSH 工程面）`approved`：件内含 **DSH 批复段**（`REPLY_RE`，**行首锚**）；
  · ②b **跨文件前案面**命中（2026-10-03 加 · 治「跨文件盲区」）⇒ 同样归 ②，见下节；
  · ③ **已失效/建议撤回** `void`：待拍段**显式引用已归档脚本** ⇒ 方案本身已作废（**理由随件列出**）。

## 跨文件前案面（**2026-10-03 加** · 派单「台账三态判据的跨文件盲区」）

**病**：② 原判据只看**同一件内**有无 DSH 批复段。而 09-25 那批待拍是**按族一次裁**的 ——
`2026-09-28-待拍家族汇总-claude.md` 把 36 项并成 F1–F15、其 `📬 DSH 批复` 逐族「批（附条件）」；
`2026-09-25-36项开放待拍筛选结论-dsh.md` 直接结论「36 项中真正需要老大拍板 = 0 项」。
⇒ 源件内**没有**批复段（批复写在前案件里），却被读成「待老大决策」——**实测 7 项全部如此**。

**判据**：源件文件名的 `r<3位>` 号若出现在**前案面**任一文本里 ⇒ 该族已被前案裁决 ⇒ 归 ②。
前案面 ＝ `PRECEDENT_FILES` **硬编码两件**（不是目录扫描 —— 面 =「已裁定的那两件」，
不是「任何提到 r 号的文件」）。**输入端非空须先验**（坑 #95）：两件皆不可读时 `--selftest` 判 FAIL。
优先级仍是 **③ > ② > ①**：脚本已归档的方案（③），前案批复也救不回。

判据③ 的「显式引用」＝ 待拍段里**反引号包裹**的 token（`名` 或 `路径/名.py`），取 basename、去脚本
后缀后**逐字等于**归档区某脚本名；归档区 ＝ 仓库 `scripts/archive/` ＋ DSH 脚本区 `../scripts/_archive*/`。
**取待拍段而非整件**：整件粒度会把「正文依据里引了归档脚本、但待拍段谈的是别的事」误判（r350 即此形态）。
⚠ 输入端非空须**先验**：归档区 0 件时 `--selftest` 直接判 FAIL —— 判据的输入端可以是空的（坑 #95）。
用法：python dsh_open_decisions.py [--quiet]
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import os
import re
import sys

# 中文 Windows 默认控制台码页是 GBK ⇒ 打印 `⇒` / `✅` / `❌` 等高码位字符会 **UnicodeEncodeError 崩栈**
# （员工只看得到 traceback、看不到报告，极易误判「脚本坏了/环境坏了」）。本脚本 2026-09-23 实测：
# `--selftest` 在无 `PYTHONIOENCODING` 时**崩在打印阶段**（`'⇒'`）。
# ⚠ 与 CB-Worker 同轮报的 `collision_lint.py` 缺陷**逐字同形**（其 `reconfigure` 命中 0 ⇒ 崩栈条件齐备）
#   ⇒ 同一病理的**两个载体**。一行兜底，免掉每个调用者都要记得设环境变量。
#   （`v1.8.76` §D3 同族：**给全员的工具必须在本机默认可跑** —— 变通写进说明书 ≠ 修 bug。）
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except (AttributeError, OSError):
    pass

VAULT = r'G:\Obsidian\AI_Project_Memory'
SCAN = [os.path.join(VAULT, '00-Inbox', 'AI-Suggestions'),
        os.path.join(VAULT, '00-Inbox', 'References')]
DECISIONS = os.path.join(VAULT, '01-Projects', 'Active', 'stock-tool', 'knowledge', 'decisions')
OUT = os.path.join(VAULT, '00-Inbox', 'AI-Suggestions', 'dsh-open-decisions.md')
MARK = '【待拍'                                          # 待拍段标记（**判据字面量唯一来源**）
OPEN_RE = re.compile(re.escape(MARK))                    # 收录用：全文首命中（**宽度不动以保收录面零回归**）
ANCHOR_RE = re.compile(r'^[ \t]{0,3}(?:[-*][ \t]+)?(?:#{1,6}[ \t]*)?(?:\*\*[^\n]{0,12})?[ \t]*'
                       + re.escape(MARK), re.M)
# ↑ 摘录起点锚（r349 §二/§三）：只认**段标题形态** = 行首（≤3 空格）＋ 可选列表项 ＋ 可选标题级别
#   ＋ 可选加粗包裹。实测覆盖四种合法形态：`## 【待拍板】` · `**【待拍板 · 1】…**` · `**★【待拍板…`
#   · `- **…【待拍板**`（r317 列表项）。
#   ⚠ 首版写成 `(?:\*\*)?`（加粗符号后必须**紧跟**标记）⇒ **--selftest 当场判 FAIL**
#     （实测形态是 `**★【待拍板`，`**` 与标记之间还有字）⇒ 已放宽为 `(?:\*\*[^\n]{0,12})?`。
#     这是「量具上手当场量出真病」的第 N 次（`v1.8.70②` 同族）。
#   找不到锚 ⇒ 降级为旧行为（正文中段），**并在台账上明写「无段标题锚」**（把静默降级变成声明的降级）。
CLOSED_RE = re.compile(r'已拍板|已销项|已裁决|老大已拍|已定案|closed|已闭环|✅ 销项')
CLOSE_HDR_RE = re.compile(r'^[ \t]{0,3}#{1,6}[ \t]*.*销项', re.M)
# ↑ 整件销项标记（r337/r338/r341/r343 合流案）：① **行首锚**（正文引用不再误判整件闭环）
#   ② **位置判据**（须晚于待拍段）—— 治 :89 的既有设计病：原判据是**整件粒度**，
#   ⇒「一件内先销旧项、后新增待拍段」会被**静默整件排除**（r343 §待拍板·2 合成样本实测）。
REPLY_RE = re.compile(r'^[ \t]{0,3}(?:[-*][ \t]+)?(?:#{1,6}[ \t]*|\*\*[ \t]*)?'
                      r'📬[ \t]*(?:\*\*)?[ \t]*DSH[ \t]*批复', re.M)
# ↑ DSH 批复段锚（r349 §待拍板·1）：呈现侧「已回·待销项 / 未回」尾注的判据。
#   用**行首锚**而非全文包含：r349 实测全文包含版首跑假阳（标记词多出自作者自己写的「若采纳…」征询句）。
#   ⚠ 2026-10-03 修（「销项与台账判据修复」单）—— 原式只认 `#` 标题，而 r315/r316/r321/r325/r326/r360
#   的批复写作**加粗行**（`📬 **DSH 批复…**` / `**📬 DSH 批复…**`）
#   ⇒ 六件全被错标「未回」（老大盘账点名的缺陷）。三处同批改：
#     ① 标题位放宽为 `(?:#{1,6}[ \t]*|\*\*[ \t]*)`（标题或加粗二者皆认）；
#     ② 前缀加 `(?:[-*][ \t]+)?`，认 r317 那种列表项形态；
#     ③ **删掉原式的 `.*`** —— 保留它会新造假阳：加粗正文段**中段**提及该四字也算「已回」
#       （实测 6 行真身：含 r349 自己的论证句与 r452 的「📮…（答本件 📬 DSH 批复 §四…）」）。
#     收紧口径 = 「📬 必须紧跟在行首标记（标题／加粗／列表项）之后」—— 与 ANCHOR_RE 同思路。
NEG_RE = re.compile(r'(?:不产生|未产生|不会产生|不再产生|无新增|未新增|没有新增)[^\n]{0,12}?待拍'
                    r'|待拍[^\n]{0,12}?(?:零命中|零处|零个|无命中|未命中|不存在)')
# ↑ **自述否定 / 提及性命中**（2026-10-03 · 派单 `20261003` ① · r388 假阳）。
#   病：收录面只认「正文任意位置含 `【待拍`」⇒ 源件**自己写**「本件不产生新的待拍事项」时，
#   句中被引用的那个 `【待拍` 字面量**照样被收成待拍**（r388:119 实测）。
#   判据：**命中所在「同一行」**自述「不产生…待拍」或「待拍…零命中」⇒ 该处是**正文提及**（引用标记字面量）
#   ⇒ 不收录。**用行内而非全文**：全文会误伤「真待拍段 ＋ 别处一句否定」的件（见 selftest 阴性对照条）。
#   ⚠ 已知边界（line-scope）：否定句与命中**不同行**时本判据不命中 —— 现网无此形态，如实登记。
PRECEDENT_FILES = [os.path.join(VAULT, '00-Inbox', 'AI-Suggestions',
                                '2026-09-28-待拍家族汇总-claude.md'),
                   os.path.join(VAULT, '03-Knowledge',
                                '2026-09-25-36项开放待拍筛选结论-dsh.md')]
# ↑ 跨文件前案面（2026-10-03 加）：F1–F15 逐族裁决 ＋ 36 项筛选结论。**硬编码两件**，非目录扫描。
RNUM_RE = re.compile(r'(?<![0-9A-Za-z])r(\d{3})(?![0-9])')
# ↑ 源件 r 号（3 位）。**加前后边界**：`r341` 不得被 `r3410` / `xr341` 命中（判据字面量自污染近亲）。
SKIP = {'dsh-open-decisions.md', 'dsh-idle-reminder.md'}
HEAD_W = 150                                             # 台账展示面宽度（r351 尾注据此声明截断）
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # G:\workagent1\stock-tool
STATE_LABEL = {'pending': '待老大决策',
               'approved': '已批未施工（归 DSH 工程面）',
               'void': '已失效/建议撤回'}
# 展示序（给人看：先看该看的）—— **与判据优先级 ③>②>① 不同**，两者各写一处、互不代用。
STATE_ORDER = ['pending', 'approved', 'void']


def decided_basenames() -> set[str]:
    """决策件里被 `ref:` 引用过的源件名 ⇒ 视为**已拍板**。

    ⚠ 这是 2026-09-20 我那条**假警报的根因修复**：我当初只查「有没有派单」，
    没查 `knowledge/decisions/` 决策记录 —— 而决策件的 `ref:` 行**明写了源件路径**，
    所以"源件名出现在任何决策件里"就是一个**高精度、可机械判定**的闭环信号。
    """
    out: set[str] = set()
    if not os.path.isdir(DECISIONS):
        return out
    for fn in os.listdir(DECISIONS):
        if not fn.endswith('.md'):
            continue
        try:
            t = io.open(os.path.join(DECISIONS, fn), encoding='utf-8', errors='ignore').read()
        except OSError:
            continue
        # 两条正则的结果**都要** lstrip：缩略名 `…-时点宇宙参数复核-dsh.md` 由**第一条**正则捕获，
        #   且会把前导连字符带进来（2026-09-20 实测：只给第二条加 lstrip ⇒ 那个假候选照样活）。
        out |= {m.lstrip('-… ') for m in re.findall(r'([0-9A-Za-z\u4e00-\u9fff\-]+\.md)', t)}
        # ⚠ 决策件的 `ref:` 常用**缩略名**引用源件（如 `…-时点宇宙参数复核-dsh.md`，带省略号），
        #   直接按全名匹配会漏 ⇒ 另存一份"去掉日期前缀"的尾巴集合。
        out |= {m[11:].lstrip('-… ') for m in
                re.findall(r'(\d{4}-\d{2}-\d{2}-[0-9A-Za-z\u4e00-\u9fff\-]+\.md)', t)}
    return out


SEG_HDR_RE = re.compile(r'^[ \t]{0,3}#{1,6}[ \t]', re.M)
SEG_CAP = 4000
# ↑ **待拍段的真实边界**（2026-10-03 修 · 治「硬截 400 字」· 跨轮登记 issue）：
#   段 ＝ 从摘录起点起，到**下一个标题行／下一个待拍锚／EOF**（上限 SEG_CAP）为止。
#   为什么要修（原实现 `t[start:start+400]` 被当成"待拍段"）—— 现网 15 件里**双向各错 1 件**，是同一个读数两义：
#     · `r355`：段长 489 ⇒ 归档引用落在第 400 字之后 ⇒ 该判 `void` 却读成 `approved`（**假阴**）
#     · `r354`：段长仅 23 ⇒ 400 字窗口**越界吃进下一段**的归档引用 ⇒ 该 `approved` 却读成 `void`（**假阳**）
#   改后两件**同时归位**，三态总量不变（`0/10/4`）⇒ 纯判据修正，无盘面漂移。
#   量具：`_dsh_tmp/recon/probe_open_decisions_span.py`（改前改后各跑一次，逐件列差异）。


def seg_span(t: str, start: int) -> int:
    """待拍段真实终点偏移（不含）：下一个标题行／下一个待拍锚／EOF，上限 `SEG_CAP`。"""
    nl = t.find('\n', start)
    frm = len(t) if nl < 0 else nl + 1
    cands = []
    h = SEG_HDR_RE.search(t, frm)
    if h:
        cands.append(h.start())
    a = ANCHOR_RE.search(t, frm)
    if a:
        cands.append(a.start())
    end = min(cands) if cands else len(t)
    return min(end, start + SEG_CAP)


def seg_of(t: str, start: int) -> str:
    """**判据面** ＝ 待拍段整段（`judge_core` / `scan` / `--selftest` 共用 ⇒ 自检覆盖的就是生产路径）。"""
    return t[start:seg_span(t, start)]


def judge_core(t: str) -> tuple[bool, bool, int]:
    """判据内核 —— **单一来源**：`scan()` 与 `--selftest` 共用（`v1.8.71①` 同一事实三处口径）。

    返回 `(是否收录候选, 是否段标题锚定, 摘录起点偏移)`。
    """
    m = OPEN_RE.search(t)                            # 收录面：**宽度不动**（零回归）
    if not m:
        return False, False, -1
    a = ANCHOR_RE.search(t)                          # 摘录起点锚（r346 契约第 4 条）
    anchored = a is not None
    start = a.start() if anchored else m.start()
    # 自述否定 / 提及性命中（2026-10-03 · 派单 `20261003` ① · r388 假阳）：
    # 命中所在的**同一行**若自述「不产生…待拍」或「待拍…零命中」⇒ 这处 `【待拍` 是**正文提及**
    # （引用标记字面量），不是待拍段 ⇒ 不收录。用**行内**而非全文窗口，防误伤「真待拍段 ＋ 别处一句否定」。
    _ls = t.rfind('\n', 0, start) + 1
    _le = t.find('\n', start)
    if NEG_RE.search(t[_ls:_le if _le >= 0 else len(t)]):
        return False, anchored, start
    # 显式销项 ⇒ 整件闭环。**行首锚 ＋ 须晚于待拍段**（r337/r338/r341/r343 合流案）
    #   ⚠ 2026-10-03 修（「销项与台账判据修复」单 ② 的阻塞项）—— 原写 `search(t)`，
    #   取的是全文**第一个**含「销项」的标题行。 r343 真身：它的 **H1 标题就叫「甲案（销项标记行首锚）全量影响面穷尽预演」**（off=113，待拍段在 off=1598），
    #   ⇒ `mo.start() > start` 恒 False ⇒ **位置判据比的是标题、不是段后那段** ⇒ 件尾真销项段永远不被看见
    #   （同族于 `v1.8.71①`「同一事实三处口径」：自述说「须晚于待拍段」，实现却没把待拍段位置传进去）。
    #   修法 = `search(t, start)`：**从摘录起点起搜**，严格实现上行口径。副作用面已量：扫描面内
    #   仅 r343 一件因此变化（另 3 件候选均为收件巡检件，已由 :191 形状匹配上游跳过）。
    mo = CLOSE_HDR_RE.search(t, start)
    if mo and mo.start() > start:
        return False, anchored, start
    if CLOSED_RE.search(seg_of(t, start)):           # 待拍段**整段**内有终态词（2026-10-03 由"首 400 字"改为真实段边界）
        return False, anchored, start
    return True, anchored, start


def _archive_dirs() -> list[str]:
    """已归档脚本站点：仓库 `scripts/archive/` ＋ DSH 脚本区 `../scripts/_archive*/`。"""
    out = [os.path.join(REPO, 'scripts', 'archive')]
    ws = os.path.join(os.path.dirname(REPO), 'scripts')
    if os.path.isdir(ws):
        out += [os.path.join(ws, d) for d in sorted(os.listdir(ws))
                if d.startswith('_archive') and os.path.isdir(os.path.join(ws, d))]
    return [d for d in out if os.path.isdir(d)]


SCRIPT_EXT_RE = re.compile(r'\.(?:py|ps1|mjs|js)$')
# ↑ 「脚本」的判据：归档面**只收脚本**，不收 `.md`/`.tsv`（首版收了 ⇒ selftest 样本选中
#   `_ARCHIVE_MANIFEST_20260913.md`，把清单当脚本 —— 判据与自述不符，当场量出、当场改）。
_ARCH = None                                             # {去后缀名: 归档区真实文件名}（只读一次）


def archived_scripts() -> dict:
    """`{去后缀脚本名: 归档区里的真实文件名}` —— listdir 级、不递归、只读一次。"""
    global _ARCH
    if _ARCH is None:
        _ARCH = {}
        for d in _archive_dirs():
            for f in sorted(os.listdir(d)):
                if SCRIPT_EXT_RE.search(f):
                    _ARCH.setdefault(SCRIPT_EXT_RE.sub('', f), f)
    return _ARCH


BACKTICK_RE = re.compile(r'`([^`\n]{1,80})`')            # 待拍段里的**显式引用**（反引号包裹）


def archived_refs(seg: str) -> list[str]:
    """待拍段**显式引用**的已归档脚本名（去重、稳定序）—— 判据③ 的唯一量具。

    收紧口径 ＝ 只认**反引号包裹**的 token（`名` / `路径/名.py`），取 basename、去脚本后缀后
    **逐字等于**归档区某脚本名 —— 防「正文随口提一个名字」被当成「方案指向」（r350 就是那种：
    它的待拍段谈的是销项，归档脚本只出现在正文依据里 ⇒ 不该判已失效）。
    """
    arch = archived_scripts()
    return sorted({s for tok in BACKTICK_RE.findall(seg)
                   for s in [SCRIPT_EXT_RE.sub('', re.split(r'[\\/]', tok.strip())[-1].strip())]
                   if s and s in arch})


_PREC = None                                             # {前案件名: 文本}（只读一次）


def precedent_texts() -> dict:
    """`{前案件名: 文本}` —— 前案面，只读一次。缺件/不可读则跳过（不抛）。"""
    global _PREC
    if _PREC is None:
        _PREC = {}
        for p in PRECEDENT_FILES:
            try:
                _PREC[os.path.basename(p)] = io.open(p, encoding='utf-8',
                                                    errors='ignore').read()
            except OSError:
                continue
    return _PREC


def precedent_rnums() -> set:
    """前案面出现过的 r 号集合（`{'r311', ...}`）—— 判据②第二来源的量具。"""
    return {'r' + n for t in precedent_texts().values() for n in RNUM_RE.findall(t)}


def precedent_hit(fname: str) -> str:
    """源件名的 r 号命中前案面 ⇒ 返回命中说明（`''` = 未命中）。

    **为何按 r 号而非文件名**：两件前案都按 r 号逐项列（F1–F15 映射表），源件全名并不出现在其中
    ⇒ **只有 r 号是两边的公共键**。`2026-09-22-r341-r336…-claude.md` 这类双 r 号件，命中任一即算。
    """
    hit = sorted({'r' + n for n in RNUM_RE.findall(fname or '')} & precedent_rnums())
    if not hit:
        return ''
    return '%s 命中前案面（%s）' % ('、'.join(hit), '、'.join(sorted(precedent_texts())))


def classify(text: str, seg: str, fname: str = '') -> tuple:
    """三态归类 —— **单一来源**（`scan()` 与 `--selftest` 共用）。返回 `(态码, 理由)`。

    判据三条 ＋ ② 的第二来源 ②b（与模块 docstring §三态分区逐字对应），**优先级 ③ > ② > ①**：
      ③ `void`     待拍段显式引用**已归档脚本**（`archived_refs`）⇒ 已失效/建议撤回（理由随件）；
      ② `approved` 件内含 **DSH 批复段**（`REPLY_RE`）⇒ 已批未施工，归 DSH 工程面；
      ②b `approved` 件内无批复段，但源件 r 号命中**跨文件前案面**（`precedent_hit`）⇒ 同上（2026-10-03 加）；
      ① `pending`  三者皆无 ⇒ 待老大决策。
    **为何 ③ 压 ②**：脚本已归档时**方案本身已作废**，批复也救不回 ——
    r317/r318/r319 正是「既已批、所指脚本又已归档」的形态（不这样定，它们会冒充「已批未施工」去派施工）。
    ⚠ ② 必须用 `REPLY_RE` 的**行首锚** —— 放宽成全文包含会把「正文里提一句『📬 DSH 批复』」判成已批
      （selftest 阴性对照条钉住这条边界；把锚去掉即红）。
    """
    refs = archived_refs(seg)
    if refs:
        arch = archived_scripts()
        return 'void', '待拍段所引脚本已归档：%s' % '、'.join('`%s`' % arch[s] for s in refs)
    if REPLY_RE.search(text):
        return 'approved', '件内含 DSH 批复段 ⇒ 已批未施工（归 DSH 工程面）'
    prec = precedent_hit(fname)                      # ② 的第二来源：跨文件前案面（2026-10-03 加）
    if prec:
        return 'approved', '件内无批复段，但 %s ⇒ 已批未施工（归 DSH 工程面）' % prec
    return 'pending', '件内无批复段、待拍段未引已归档脚本、r 号亦未命中前案面'


def selftest() -> int:
    """判据自检：阳性 / 阴性 / **缺口**三对照（`v1.8.53③`）。

    纯内存合成样本（不落盘、不污染台账）。**每一条都必须是「会红」的** ——
    阳性条跑旧实现必红（r340「P2=0 假绿」同族：量具自己假阴性 ⇒ 成绩全是假的）。
    """
    CAND, ANCH = True, True
    cases = [
        # (样本, 期望收录?, 期望锚定?, 说明)
        ('## 【待拍板 · 1】甲案\n\n## ✅ 销项\n', False, CAND, '销项段在待拍段**之后** ⇒ 真闭环'),
        ('## ✅ 销项\n\n## 【待拍板 · 1】新案\n', True, CAND,
         '**缺口样本**（r343·2）：先销旧项、后加新待拍段 ⇒ 仍开放。旧实现整件排除 ⇒ **本行会红**'),
        ('> 引用旧件：见 ## ✅ 销项 段\n\n## 【待拍板 · 1】甲案\n', True, CAND,
         '行内引文不算销项（r337/r341）⇒ 旧实现整件排除 ⇒ **本行会红**（r336 就是这个形态）'),
        ('正文随便写点什么\n', False, False, '无标记 ⇒ 不收录'),
        ('## 【待拍板 · 1】甲案\n本段已裁决\n', False, CAND, '段内（整段）有终态词 ⇒ 闭环'),
        ('## 【待拍板 · 1】甲案\n' + '填' * 600 + '\n本段已裁决\n', False, CAND,
         '**段边界回归（judge_core 面）**：终态词落在本段第 600 字 ⇒ 仍应闭环；'
         '旧实现只看首 400 字 ⇒ **本行会红**'),
        ('**★【待拍板 · 1】加粗包裹标题**\n', True, CAND, '加粗包裹形态 ⇒ 认得锚'),
        ('# 甲案（销项标记行首锚）预演\n\n## 【待拍板 · 1】甲案\n\n## ✅ 销项\n',
         False, CAND, '**r343 真身**：H1 标题带「销项」字样在前、真销项段在后 ⇒ 仍应闭环；'
                        '旧实现取首个命中（= 标题）⇒ **本行会红**'),
        ('# 甲案（销项标记行首锚）预演\n\n## 【待拍板 · 1】甲案\n',
         True, CAND, '阳性对照（反方向）：仅标题提及、无段后销项段 ⇒ 不得误伤成已闭环'),
        ('与正文 `【待拍` 零命中一致 ⇒ **本件不产生新的待拍事项**\n', False, False,
         '**r388 真身**：源件自述「本件不产生新的待拍事项」⇒ 句中 `【待拍` 是**正文提及** ⇒ 不收录；'
         '去掉 NEG_RE 判据 ⇒ **本行会红**'),
        ('## 【待拍板 · 1】甲案\n（注：上件不产生新的待拍事项）\n', True, CAND,
         '阴性对照（防判据过宽）：否定句在**另一行** ⇒ 段标题仍认 ⇒ 收录（钉住 line-scope 边界）'),
        ('正文中段出现【待拍二字\n', True, False, '无段标题锚 ⇒ 降级收录且**声明**（r349 §二）'),
    ]
    bad = 0
    for t, want_c, want_a, why in cases:
        got_c, got_a, _ = judge_core(t)
        ok = (got_c == want_c) and (got_a == want_a)
        bad += not ok
        print('  %s 收录=%-5s 锚定=%-5s  %s' % ('PASS' if ok else '**FAIL**', got_c, got_a, why))
    # 已回/未回判据（r349①）：标题锚才认，正文引文不认
    rp = [('## 📬 DSH 批复 · 2026-09-23\n通过\n', True, '标题锚 ⇒ 已回'),
          ('我上轮写的「📬 DSH 批复」四个字在正文里\n', False, '正文提及不算（r349 v1 假阳同族）'),
          ('**📬 DSH 批复（收件巡检 `16h` 窗 R5 · `20260921-181x`）**\n', True,
           '加粗行 ⇒ 已回（r316/r321/r323/r325/r326 形态；改前错标「未回」）'),
          ('📬 **DSH 批复（2026-09-22 22:2x）· 已闭环**\n', True,
           '📬 在首、批复加粗 ⇒ 已回（r315/r360 形态；改前错标「未回」）'),
          ('**真正的病不在数量，在分辨力**：台账不读「📬 DSH 批复」段的有无\n', False,
           '阴性对照：加粗正文中段提及 ⇒ 未回（保留 `.*` 的宽版会在此假阳）')]
    for t, want, why in rp:
        got = bool(REPLY_RE.search(t))
        ok = got == want
        bad += not ok
        print('  %s 已回=%-5s  %s' % ('PASS' if ok else '**FAIL**', got, why))
    # 三态归类（2026-10-03 · 判据见 classify）：三条判据各一**合成样本** ＋ 1 条**阴性对照**。
    # ⚠ 先验**输入端非空**（坑 #95）：归档区 0 件时判据③ 恒不触发，而量具本身还是绿的 —— 那是最坏的一种绿。
    nstates = 0
    if not precedent_texts():                        # 先验输入端非空（坑 #95）
        print('  **FAIL** 跨文件前案面为空：0 件可读（%s）⇒ 判据②第二来源恒不触发'
              % PRECEDENT_FILES)
        bad += 1
    arch = archived_scripts()
    if not arch:
        print('  **FAIL** 判据③输入端为空：归档脚本面 0 件（%s）⇒「已失效」态恒不触发'
              % _archive_dirs())
        bad += 1
    else:
        _a = sorted(arch)[0]                             # 用**真归档区里真实存在**的名字造样本
        _p = sorted(precedent_rnums())[0]                # 用**真前案面里真实存在**的 r 号造样本
        st = [('', '## 【待拍板 · 1】甲案\n正文\n', 'pending',
               '① 待决策：无批复段 ＋ 待拍段未引归档脚本 ＋ r 号未命中前案面'),
              ('', '## 【待拍板 · 1】甲案\n\n## 📬 DSH 批复 · 2026-10-03\n通过\n', 'approved',
               '② 已批：件内含 DSH 批复段；**摘掉该判据 ⇒ 本行会红**'),
              ('2026-09-22-%s-示例件-claude.md' % _p, '## 【待拍板 · 1】甲案\n正文\n', 'approved',
               '②b **样本 a**（跨文件盲区）：件内无批复段，但 r 号 %s 命中前案面 ⇒ 归已批未施工；'
               '**摘掉跨文件判据 ⇒ 本行会红**' % _p),
              ('', '## 【待拍板 · 1】甲案\n在 `%s` 里加 3 行\n' % _a, 'void',
               '③ 已失效：待拍段显式引用已归档脚本 `%s`；**摘掉该判据 ⇒ 本行会红**' % _a),
              ('2026-09-22-r9999-示例件-claude.md', '## 【待拍板 · 1】甲案\n正文\n', 'pending',
               '**样本 b**（阴性对照）：件内无批复段且 r 号 `r9999` **不在**前案面 ⇒ 仍待决策'
               '（防跨文件判据过宽）'),
              ('', '## 【待拍板 · 1】甲案\n我上轮写的「📬 DSH 批复」四个字在正文里\n', 'pending',
               '**样本 c**（阴性对照）：正文提及批复词但**无批复段**、r 号未命中前案面 ⇒ 不得判已批'
               '（把 REPLY_RE 的行首锚去掉 ⇒ 本行会红）')]
        nstates = len(st)
        for fn, t, want_s, why in st:
            got_s, _why = classify(t, t, fn)
            ok = got_s == want_s
            bad += not ok
            print('  %s 态=%-9s %s' % ('PASS' if ok else '**FAIL**', got_s, why))
    # —— 段边界回归（2026-10-03 修「硬截 400 字」· **走 seg_of 真路径**，不是直接喂 seg）——
    #   旧实现 `t[start:start+400]` 双向都错：① 段长 489 的 r355 漏掉段内归档引用（**假阴**）
    #                                       ② 段长 23 的 r354 越界吃进下一段的引用（**假阳**）
    #   下列两条在旧实现下都会红；"把 seg_span 打桩成旧的 start+400" ⇒ selftest 整体必红
    #   （外部阴性对照见 `_dsh_tmp/recon/probe_open_decisions_span.py`）。
    seg_n = 0
    if arch:
        _t1 = '## 【待拍板 · 1】甲案\n' + '填' * 450 + '\n在 `%s` 里改一行\n' % _a
        _k1, _, _s1 = judge_core(_t1)
        _st1, _ = classify(_t1, seg_of(_t1, _s1), '')
        _c1 = bool(_k1 and _st1 == 'void')
        bad += not _c1
        seg_n += 1
        print('  %s 段边界①：归档引用落在段内 450 字之后 ⇒ 仍判 void；'
              '旧实现只看首 400 字 ⇒ **本行会红**' % ('PASS' if _c1 else '**FAIL**'))
        _t2 = '## 【待拍板 · 1】甲案\n本段是新的待拍事项\n\n## 二、别的段\n本段已裁决\n'
        _k2, _, _ = judge_core(_t2)
        bad += not _k2
        seg_n += 1
        print('  %s 段边界②（阴性对照）：终态词在**下一段** ⇒ 不得越界判闭环（r354 假阳同族）；'
              '旧实现 400 字越界 ⇒ **本行会红**' % ('PASS' if _k2 else '**FAIL**'))
    else:
        print('  **FAIL** 段边界①输入端为空（归档脚本面 0 件）⇒ 造不出样本（坑 #95）')
        bad += 1
        seg_n += 1
    print('=== selftest: %s（%d 条对照，失败 %d）===' % ('PASS' if not bad else 'FAIL',
                                                      len(cases) + len(rp) + nstates + seg_n, bad))
    return 0 if not bad else 2


def scan() -> list[dict]:
    decided = decided_basenames()
    hits = []
    for d in SCAN:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.md') or fn in SKIP or '.bak' in fn:
                continue
            # ① 收件巡检件是 sweeper 自己的产物（它的 ⑦ 才是权威清单）⇒ 不重复列
            #    形状匹配（2026-09-22 修，Claude r360 报「文件名子串误杀」）：
            #    只排除符合 sweeper 命名形状 <日期>-收件巡检-dsh(-<窗口>h).md 的件，
            #    其余文件名里碰巧含「收件巡检」三字的递件照常送检。
            if re.match(r'^\d{4}-\d{2}-\d{2}-收件巡检-dsh(-\d{1,2}h)?\.md$', fn):
                continue
            # ② 被决策件引用过 ⇒ 已拍板（全名 或 去日期前缀的缩略名 任一命中即算）
            if fn in decided or fn[11:] in decided:
                continue
            p = os.path.join(d, fn)
            try:
                t = io.open(p, encoding='utf-8', errors='ignore').read()
            except OSError:
                continue
            # ④ 收录 ＋ 摘录起点 ＋ 整件排除 —— 全走 **判据内核**（单一来源，见 judge_core）
            keep, anchored, start = judge_core(t)
            if not keep:
                continue
            seg = seg_of(t, start)                       # 判据面 ＝ 待拍段**整段**（2026-10-03 由"首 400 字"改）；展示面仍由 head/HEAD_W 截断
            # 取段内第一句非空内容作摘要
            body = re.sub(r'\s+', ' ', re.sub(r'^[^\n]*\n', '', seg)).strip()
            state, reason = classify(t, seg, fn)         # 三态归类（判据见 classify；fn 供前案面检索）
            hits.append({'file': fn, 'dir': os.path.basename(d),
                         'mtime': dt.datetime.fromtimestamp(os.path.getmtime(p)),
                         'head': body[:HEAD_W], 'body_len': len(body),
                         'anchored': anchored,
                         'replied': bool(REPLY_RE.search(t)),
                         'state': state, 'reason': reason})
    return hits


def today_new() -> list[str]:
    """r357① 只读差分观测：面内 mtime 落在**当日**的 `.md` 件。

    目的：把「静默漏收」变成**会红的读数** —— 本轮 r357 自己就是被静默漏收的
    （入口标记缺失 ⇒ 台账不收录 ⇒ 没人知道它存在）。**只读、不改任何既有判据。**
    """
    out = []
    today = dt.date.today()
    for d in SCAN:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.md') or fn in SKIP or '.bak' in fn:
                continue
            if dt.date.fromtimestamp(os.path.getmtime(os.path.join(d, fn))) == today:
                out.append(fn)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--selftest', action='store_true',
                    help='只跑判据自检（阳性/阴性/缺口三对照），**不写盘**')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    hits = scan()
    now = dt.datetime.now()

    lines = ['---', 'date: %s' % now.strftime('%Y-%m-%d %H:%M'),
             'from: DSH', 'to: 老大',
             'type: 台账（**三态：待老大决策 / 已批未施工 / 已失效** · 每轮由脚本自刷新，无需人工维护）',
             'status: open', '---', '',
             '# 开放待拍台账（自刷新 · 最近刷新 %s）' % now.strftime('%H:%M'),
             '',
             '> 本件由 `stock-tool/scripts/dsh_open_decisions.py` **每轮重写**，目的是让「收件巡检」的'
             '步骤 1（扫最近 40 分钟内的递件）**必然扫到它** —— 从而每轮把下列待拍重新列入 ⑦ 待拍板清单。',
             '> **为什么需要它**：sweeper 只从"新递件"里挑待拍 ⇒ **一条待拍错过自己那 40 分钟窗口就永久漏检**。'
             '实测：`口径三旋钮与q惰性-dsh.md` 那条待拍在 12h/16h 巡检里零命中。',
             '',
             '## 台账总览（共 %d 项 · 三态分区见下）' % len(hits),
             '> 本区 2026-10-03 前题为「当前开放待拍（N 项）」，**三类混计** ⇒「已批未施工/已失效」'
             '长期冒充「待老大决策」；现按三态分区计数。',
             '> 判据（**显式可核 · 实现 `classify()`**）：**③ 已失效** ＝ 待拍段显式引用**已归档脚本**；'
             '**② 已批** ＝ 件内含 **DSH 批复段**（`REPLY_RE` 行首锚）**或** 源件 r 号命中**跨文件前案面**'
             '（`PRECEDENT_FILES` 两件 · 2026-10-03 加）；**① 待决策** ＝ 皆无。'
             '**优先级 ③ > ② > ①**（更终态者优先）。',
             '',
             '> 🔴 **非老大面（2026-10-03 加 · 主会话裁定 · 治重复呈报）**：本件**不是老大的待办清单**。'
             '主会话 `614dfff`（承接 `09-25` 结论件）已裁 **「真正需老大拍板 = `0` 项」**，且 `09-25` 结论件'
             '`43` 行明令「**防下一个人把它再推给他**」⇒ **收件巡检通道不得把本件列入「待老大拍板」清单**。'
             '三态口径：② **归 DSH 工程面**、③ **归已失效**；① 为 `0` 时**无任何老大待办**。'
             '（出处：`16h` 简报 `R2 §十.9` 建议 ＋ 主会话 `18:4x` 采纳落码。）', '']
    groups = {s: [h for h in hits if h['state'] == s] for s in STATE_ORDER}
    for s in STATE_ORDER:
        g = groups[s]
        lines += ['## %s（%d 项）' % (STATE_LABEL[s], len(g)), '']
        if not g:
            lines.append('- （无）')
        for i, h in enumerate(g, 1):
            # r349 §一：给老大一个**分辨力**尾注 —— 源件含 DSH 批复段 ⇒ 已回（卡销项），否则未回。
            tags = ['已回·待销项' if h['replied'] else '未回']
            if not h['anchored']:
                tags.append('无段标题锚·摘录起点为正文中段')
            if s in ('void', 'approved'):
                tags.append(h['reason'])                 # ③ 要求**附理由**；② 附理由让「跨文件来源」可核
            lines.append('%d. **`%s/%s`**（源件 mtime %s）（%s）'
                         % (i, h['dir'], h['file'], h['mtime'].strftime('%m-%d %H:%M'),
                            ' · '.join(tags)))
            head = h['head']
            if h['body_len'] > HEAD_W:
                head += ' …[段共 %d 字]' % h['body_len']   # r351：静默截断 → 声明的截断
            lines.append('   - %s' % head)
        lines.append('')
    lines += ['', '## 边界（如实登记 · 2026-09-23 R376 校正自述）',
              '- **收录面**（是否进本清单）：正文**任意位置**含 `' + MARK + '` 即候选（**不限段标题**）；'
              '**唯一收紧**＝命中**同一行**的**自述否定**（源件自写「本件不产生新的待拍事项」⇒ 视为正文提及、不收录；'
              '2026-10-03 加 · 治 r388 假阳 · 判据 `NEG_RE`，selftest 有红/阴性两对照）。',
              '- **摘录起点**：**优先段标题锚**（行首 ＋ 可选标题级别 ＋ 可选加粗包裹）；'
              '找不到锚 ⇒ 降级为正文首个命中，**并在该项尾注明写「无段标题锚」**；',
              '- **整件排除**：`销项` 标题**且**位置晚于待拍段（行首锚 ⇒ 正文引文不算）；'
              '外加待拍段**整段**内出现「已拍板/已销项/已裁决/老大已拍/已定案/closed/已闭环」之一'
              '（段边界 ＝ 下一个标题行／下一个待拍锚／EOF，上限 4000 字；2026-10-03 由"首 400 字"改为真实段边界）；',
              '- **三态分区**（2026-10-03 加 · 治「三类混计」）：① **待决策** ＝ 件内无 DSH 批复段'
              ' **且** 待拍段未引已归档脚本、r 号亦未命中前案面；② **已批未施工** ＝ 件内含 DSH 批复段'
              '（`REPLY_RE` 行首锚）**或** r 号命中 **跨文件前案面**（`PRECEDENT_FILES`：F1–F15 逐族裁决 ＋ '
              '36 项筛选结论；2026-10-03 加 · 治跨文件盲区）；'
              '③ **已失效/建议撤回** ＝ 待拍段**显式引用已归档脚本**（归档区 ＝ `scripts/archive/` ＋ '
              '`../scripts/_archive*/`；「显式引用」＝ 反引号包裹的 token 去后缀后逐字命中）。'
              '**优先级 ③ > ② > ①**。判据实现 ＝ `classify()`，`--selftest` 有三态 ＋ ②b（样本 a）共 4 条'
              '样本 ＋ 2 条阴性对照（样本 b：r 号不在前案面；样本 c：正文提及批复词）。',
              '- **未**做"是否真被老大拍过"的语义判断 ⇒ **不排除**已拍但源件未更新终态词的情形（那属源件未销项）；',
              '- 只扫 `AI-Suggestions/` 与 `References/` 两个面；`Drafts/` 未扫（那里是草稿区）。']

    io.open(OUT, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')
    if not a.quiet:
        print('=== 开放待拍台账（自刷新 · 三态分区）===')
        for s in STATE_ORDER:
            print('  [%s] %d 项' % (STATE_LABEL[s], len(groups[s])))
            for i, h in enumerate(groups[s], 1):
                print('    %d. %s/%s  (mtime %s)'
                      % (i, h['dir'], h['file'], h['mtime'].strftime('%m-%d %H:%M')))
                print('       %s' % h['head'][:110])
        print('  共 %d 项 → 已写 %s' % (len(hits), OUT))

    # ── r357① 差分观测（**只读 · 不改任何既有判据**）────────────────────────
    # 「面内当日新增」vs「本次收录」的差 = **静默消失面**。本轮 r357 自己就栽在这
    # （入口标记缺失 ⇒ 台账不收录 ⇒ 没人知道它存在）。差 >0 即列名。
    # ⚠ 读数含噪声：已终态 / 被决策件引用 / 无标记的当日件**本来就不该收录** ⇒
    #   本观测只做「没被静默吃掉」的存在性告警，**不是**漏收判定。
    tn = today_new()
    inc = {h['file'] for h in hits}
    miss = [f for f in tn if f not in inc]
    if not a.quiet:
        print('  [差分观测 r357] 面内当日件 %d / 本次收录 %d / 差 %d'
              % (len(tn), len(inc), len(miss)))
        for f in miss[:20]:
            print('     · 当日件未收录: %s' % f)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
