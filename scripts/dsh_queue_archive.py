# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""派单队列归档（README「归档约定」2026-09-14 立）：把终态单移入 _archive\\，把队列压回 100 以内。

安全设计（对齐 AGENTS.md 删除类三铁律 + README 归档约定）：
  · **只移不删**（shutil.move，内容零改动、status 不改）；
  · 只动 `status: done` / `cancelled`（README 定义的终态）；**dead-letter 保留**（要老大裁决）；
  · `superseded` **2026-10-16 老大拍板：改为可归档终态**（原「保留」使队列永不缩、红线恒红；仍**只移不删**、可回滚）；
  · **保留最近一天（今天 09-20）的终态单**，避免打断在途引用；
  · **pending / acknowledged 一个都不动**（watcher 只对 pending 打铃）；
  · 先干跑；`--apply` 才真移；移完写清单 + 复核计数。

用法：python dsh_queue_archive.py [--apply]
"""
from __future__ import annotations

import io
import os
import re
import shutil
import sys
from datetime import datetime

Q = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue'
ARC = os.path.join(Q, '_archive')
LOG_DIR = r'G:\workagent1\stock-tool\logs'
KEEP_DATE_PREFIX = datetime.now().strftime('%Y%m%d')   # 今天的不动


def status_of(path: str) -> str:
    t = io.open(path, encoding='utf-8', errors='replace').read()
    fm = t.split('---')[1] if t.startswith('---') else ''
    m = re.search(r'^status:\s*(.+)$', fm, re.M)
    return (m.group(1).strip() if m else '')


# ── 2026-09-26 修（DSH 亲历事故）：**销项判据** —— `status: done` 只是「交付声明」，
#    按 `AGENTS.md` v1.8.5②「销项权归 DSH」，它**不等于**「已结案」。
#    病灶：09-26 08:37（启动补跑）本脚本按旧判据把 **DSH 明确判「暂不销项」** 的
#    `20260925-2300-dsh-claude-concept-member-stall.md`（Claude 交付时置 `done`）移出活动队列
#    ⇒ **未结项被移出活动队列 = 静默丢单**。且旧自检只覆盖 `pending/acknowledged` ⇒ 拦不住。
#    修法照 `AGENTS.md` L997「收窄到原文形状」：标题行含 `DSH` ∧ 含正面整句 ∧ **不含否定形状**。
# 2026-12-14（b28 收尾）：补两个**实际存在**的写法 —— 实测 37 个 done 里大量写的是
# `## ✅ 销项 DSH · 2026-10-04`（销项在前）和 `## ✅ DSH 验收（…）`，而原正则只认
# `DSH 销项`（DSH 在前）⇒ 明明已销项却判 is_closed=False，被永久留在队列。
POSITIVE = re.compile(r'验收通过[、·, ]*销项|已验结案|DSH\s*销项|销项\s*DSH|DSH\s*验收')
NEGATIVE = re.compile(r'不销项|未销项|待销项|销项权')


def is_closed(path: str) -> bool:
    """是否**真的**已销项（原文形状判据；`status` 字面量永不等于已销项）。

    ⚠ 2026-09-26 自纠（本判据第一版就栽在这条上）：**四个条件必须全判在「标题行」上**
    （`AGENTS.md` L997：标题行 ∧ 含 `DSH` ∧ 命中正面整句 ∧ 不含否定形状）。
    第一版把正面整句判在**整段**上 ⇒ **说明/复述文字会命中自己**：我追加的「纠正段」正文里
    写了「`验收通过、销项`」这几个字（在描述本 bug）⇒ 该件立刻被读成「已销项」（实测 `is_closed=True`）。
    这正是 L997 那句「**本审计件自身正文也必然复述「销项」二字 ⇒ 裸词检测器会自己命中自己**」。
    """
    text = io.open(path, encoding='utf-8', errors='replace').read()
    for seg in re.split(r'(?m)^## ', text):
        lines = seg.splitlines()
        head = lines[0] if lines else ''
        if 'DSH' not in head or NEGATIVE.search(head):
            continue
        if POSITIVE.search(head):          # ← 判在标题行上，不判整段（防自指）
            return True
    return False


def main(argv) -> int:
    apply = '--apply' in argv
    files = sorted(f for f in os.listdir(Q)
                   if f.endswith('.md') and os.path.isfile(os.path.join(Q, f)))
    # ⚠ 2026-09-20 自纠：原实现**只搬 `.md`** ⇒ `.bak` 留底**永驻**。
    #   实测队列目录 140 条目 = 23 个 .md + **114 个 .bak**；而 README 红线看的是**目录条目数**
    #   （豆包 Glob 在 188 条目时报错）⇒ 只搬 .md 等于没治到根。
    #   `.bak` 是留底证据 ⇒ 按「只归档不删除」移入 _archive\（同名可查），**不删**。
    baks = sorted(f for f in os.listdir(Q)
                  if '.bak' in f and os.path.isfile(os.path.join(Q, f)))
    total_before = len(files) + len(baks)

    by_status: dict[str, int] = {}
    move, keep = [], []
    for f in files:
        st = status_of(os.path.join(Q, f))
        by_status[st] = by_status.get(st, 0) + 1
        is_today = f.startswith(KEEP_DATE_PREFIX)
        # 2026-09-26 修：`done` 必须**另有真销项段**才可归档（`cancelled` 是人为终态，照旧）。
        if ((st in ('cancelled', 'superseded') or (st == 'done' and is_closed(os.path.join(Q, f))))
                and not is_today and f != 'README.md'):
            move.append(f)
        else:
            keep.append(f)
    bak_move = [f for f in baks if not f.startswith(KEEP_DATE_PREFIX)]
    keep += [f for f in baks if f.startswith(KEEP_DATE_PREFIX)]

    print('=== 队列现状 ===')
    print('  正式 .md = %d ｜ .bak 留底 = %d ｜ 目录条目合计 = %d  （README 红线 100）'
          % (len(files), len(baks), total_before))
    print('  status 分布 =', dict(sorted(by_status.items(), key=lambda kv: -kv[1])))
    print('\n=== 计划 ===')
    print('  移入 _archive\\ = %d 个（终态 .md %d + .bak 留底 %d）'
          % (len(move) + len(bak_move), len(move), len(bak_move)))
    print('  留在队列     = %d 个' % len(keep))
    print('  预计条目数   = %d  %s' % (len(keep), '✅ <100' if len(keep) < 100 else '❌ 仍 >=100'))
    print('\n  留队清单（前 12）：')
    for f in keep[:12]:
        print('    %-58s %s' % (f[:58], status_of(os.path.join(Q, f))))

    if not apply:
        print('\n[干跑] 未做任何改动。加 --apply 才真移。')
        return 0

    os.makedirs(ARC, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    moved = []
    for f in move + bak_move:          # 终态 .md + .bak 留底（都只移不删；同名已存在则跳过）
        src, dst = os.path.join(Q, f), os.path.join(ARC, f)
        if os.path.exists(dst):
            print(f'  跳过（归档已有同名）：{f}')
            continue
        shutil.move(src, dst)
        moved.append(f)

    # 复核：pending/acknowledged 数量必须一字不变
    after = sorted(f for f in os.listdir(Q)
                   if f.endswith('.md') and os.path.isfile(os.path.join(Q, f)))
    after_all = [f for f in os.listdir(Q) if os.path.isfile(os.path.join(Q, f))]
    st_after: dict[str, int] = {}
    for f in after:
        st = status_of(os.path.join(Q, f))
        st_after[st] = st_after.get(st, 0) + 1
    open_before = sum(v for k, v in by_status.items() if k in ('pending', 'acknowledged', ''))
    open_after = sum(v for k, v in st_after.items() if k in ('pending', 'acknowledged', ''))
    same_open = open_before == open_after
    # 2026-09-26 新增不变量（**可红**）：移走的 `.md` 必须「真已销项」或 `cancelled` ——
    # 旧版只比 `pending/acknowledged` 计数 ⇒ `done` 的误归档**拦不住**（09-26 事故即此）。
    bad_moved = [f for f in moved
                 if f.endswith('.md')
                 and status_of(os.path.join(ARC, f)) not in ('cancelled', 'superseded')
                 and not is_closed(os.path.join(ARC, f))]

    log = os.path.join(LOG_DIR, 'dispatch_queue_archive_%s.txt' % datetime.now().strftime('%Y%m%d'))
    # ⚠ 2026-09-20 自纠：上一版**无条件覆写**清单 —— 第二次跑（移 0 个）把 158 条记录**覆盖没了**，
    #   直接违背"记录即真相"。改为**追加**（每次一行运行头 + 本次移入清单），history 只增不减。
    with io.open(log, 'a', encoding='utf-8') as fh:
        fh.write('# === 运行 %s | 队列 %d → %d | 移入 %d ===\n'
                 % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), total_before, len(after), len(moved)))
        for f in moved:
            fh.write(f + '\n')

    print('\n=== 执行结果 ===')
    print('  已移入 _archive\\ = %d 个' % len(moved))
    print('  目录条目数 %d → %d  %s' % (total_before, len(after_all),
                                        '✅ <100' if len(after_all) < 100 else '❌ 仍 >=100'))
    print('  （其中正式 .md %d 个）' % len(after))
    print('  pending/acknowledged 数量：%d → %d  %s'
          % (open_before, open_after, '✅ 未受影响' if same_open else '❌ **被动了**'))
    print('  清单 =', log)
    print('  移走的 .md 全部「真已销项/cancelled」：%s%s'
          % ('✅' if not bad_moved else '❌ **有误归档**', '' if not bad_moved else ' ' + str(bad_moved)))
    # 2026-12-14 修（b27）：**退出码只看真失败，不看队列是否 <100**。
    # 立据：队列 387 条里 `pending 289` 是设计上**不许动**的（watcher 只对 pending 打铃），
    # `done 79` 又全部缺「真销项段」（实测 is_closed=True 命中 0 个）⇒ 归档脚本**不可能**
    # 把队列压到 100 以内。而 `<100` 被写成成功条件 ⇒ 每天必然 return 1 ⇒ cron 每天记 error，
    # `dispatch_queue_archive_*.txt` 自 2026-11-09 起再无产出（silent 失败 35 天）。
    # 现在：能归档的照移；`>=100` 只作告警输出，不影响退出码。真失败仍红（误归档/动了 pending）。
    if bad_moved or not same_open:
        return 1
    if len(after_all) >= 100:
        print('  ⚠ 队列仍 >=100（pending 堆积所致，归档脚本无权处理）—— 不记为失败')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
