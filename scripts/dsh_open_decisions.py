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
  · **段内终态**：待拍段首 400 字含「已拍板/已销项/已裁决/老大已拍/已定案/closed/已闭环」之一 ⇒ 闭环。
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
SKIP = {'dsh-open-decisions.md', 'dsh-idle-reminder.md'}
HEAD_W = 150                                             # 台账展示面宽度（r351 尾注据此声明截断）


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
    if CLOSED_RE.search(t[start:start + 400]):       # 待拍段首 400 字内有终态词
        return False, anchored, start
    return True, anchored, start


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
        ('## 【待拍板 · 1】甲案\n本段已裁决\n', False, CAND, '段内首 400 字有终态词 ⇒ 闭环'),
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
    print('=== selftest: %s（%d 条对照，失败 %d）===' % ('PASS' if not bad else 'FAIL',
                                                      len(cases) + len(rp), bad))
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
            seg = t[start:start + 400]                   # 待拍段的首 400 字
            # 取段内第一句非空内容作摘要
            body = re.sub(r'\s+', ' ', re.sub(r'^[^\n]*\n', '', seg)).strip()
            hits.append({'file': fn, 'dir': os.path.basename(d),
                         'mtime': dt.datetime.fromtimestamp(os.path.getmtime(p)),
                         'head': body[:HEAD_W], 'body_len': len(body),
                         'anchored': anchored,
                         'replied': bool(REPLY_RE.search(t))})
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
             'from: DSH', 'to: 老大', 'type: 台账（**开放待拍** · 每轮由脚本自刷新，无需人工维护）',
             'status: open', '---', '',
             '# 开放待拍台账（自刷新 · 最近刷新 %s）' % now.strftime('%H:%M'),
             '',
             '> 本件由 `stock-tool/scripts/dsh_open_decisions.py` **每轮重写**，目的是让「收件巡检」的'
             '步骤 1（扫最近 40 分钟内的递件）**必然扫到它** —— 从而每轮把下列待拍重新列入 ⑦ 待拍板清单。',
             '> **为什么需要它**：sweeper 只从"新递件"里挑待拍 ⇒ **一条待拍错过自己那 40 分钟窗口就永久漏检**。'
             '实测：`口径三旋钮与q惰性-dsh.md` 那条待拍在 12h/16h 巡检里零命中。',
             '',
             '## 当前开放待拍（%d 项）' % len(hits), '']
    if not hits:
        lines.append('- （无：所有待拍段均已标记终态，或本扫描面内没有待拍）')
    for i, h in enumerate(hits, 1):
        # r349 §一：给老大一个**分辨力**尾注 —— 源件含 DSH 批复段 ⇒ 已回（卡销项），否则未回。
        tags = ['已回·待销项' if h['replied'] else '未回']
        if not h['anchored']:
            tags.append('无段标题锚·摘录起点为正文中段')
        lines.append('%d. **`%s/%s`**（源件 mtime %s）（%s）'
                     % (i, h['dir'], h['file'], h['mtime'].strftime('%m-%d %H:%M'),
                        ' · '.join(tags)))
        head = h['head']
        if h['body_len'] > HEAD_W:
            head += ' …[段共 %d 字]' % h['body_len']   # r351：静默截断 → 声明的截断
        lines.append('   - %s' % head)
    lines += ['', '## 边界（如实登记 · 2026-09-23 R376 校正自述）',
              '- **收录面**（是否进本清单）：正文**任意位置**含 `' + MARK + '` 即候选（**不限段标题**）；'
              '**唯一收紧**＝命中**同一行**的**自述否定**（源件自写「本件不产生新的待拍事项」⇒ 视为正文提及、不收录；'
              '2026-10-03 加 · 治 r388 假阳 · 判据 `NEG_RE`，selftest 有红/阴性两对照）。',
              '- **摘录起点**：**优先段标题锚**（行首 ＋ 可选标题级别 ＋ 可选加粗包裹）；'
              '找不到锚 ⇒ 降级为正文首个命中，**并在该项尾注明写「无段标题锚」**；',
              '- **整件排除**：`销项` 标题**且**位置晚于待拍段（行首锚 ⇒ 正文引文不算）；'
              '外加待拍段首 400 字内出现「已拍板/已销项/已裁决/老大已拍/已定案/closed/已闭环」之一；',
              '- **未**做"是否真被老大拍过"的语义判断 ⇒ **不排除**已拍但源件未更新终态词的情形（那属源件未销项）；',
              '- 只扫 `AI-Suggestions/` 与 `References/` 两个面；`Drafts/` 未扫（那里是草稿区）。']

    io.open(OUT, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')
    if not a.quiet:
        print('=== 开放待拍台账（自刷新）===')
        for i, h in enumerate(hits, 1):
            print('  %d. %s/%s  (mtime %s)' % (i, h['dir'], h['file'], h['mtime'].strftime('%m-%d %H:%M')))
            print('     %s' % h['head'][:110])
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
