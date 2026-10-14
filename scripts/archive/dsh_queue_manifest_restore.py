# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""重建 2026-09-20 归档清单（我上一版脚本覆写掉了它）。

**重建方法（可复核，不是猜）**：
  `_archive\\` 现有文件  −  `2026-09-14` 归档清单里的文件  =  **09-14 之后被归档的集合**
  该集合应等于我 2026-09-20 17:54 那次移入的 158 个（中间无其它归档动作）。
自证：若差集大小 ≠ 158，说明有第三种来源，**本重建作废**，如实标注。
"""
import io
import os

Q = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue'
ARC = os.path.join(Q, '_archive')
LOG_DIR = r'G:\workagent1\stock-tool\logs'
OLD = os.path.join(LOG_DIR, 'dispatch_queue_archive_20260914.txt')
NEW = os.path.join(LOG_DIR, 'dispatch_queue_archive_20260920.txt')

arc = sorted(f for f in os.listdir(ARC) if f.endswith('.md'))
old_txt = io.open(OLD, encoding='utf-8').read() if os.path.exists(OLD) else ''
# ⚠ 09-14 清单的真实格式是 `<status>  <文件名>`（如 `done  20260905-….md`）——
#   上一版我把**整行**当文件名 ⇒ 143 条一条都没匹配上 ⇒ 差集错成 301。改为取**最后一个空白分隔的 token**。
old_set = set()
for ln in old_txt.splitlines():
    parts = ln.split()
    if parts and parts[-1].endswith('.md'):
        old_set.add(parts[-1])

diff = [f for f in arc if f not in old_set]
print('_archive\\ .md 总数      =', len(arc))
print('09-14 清单条目          =', len(old_set))
print('差集（09-14 之后归档）  =', len(diff))
print('我 17:54 那次报告移入    = 158')

ok = len(diff) == 158
print('\n自证：差集 == 158 ?', '✅ 成立 ⇒ 重建可信' if ok else '❌ 不成立 ⇒ 重建作废')

body = ['# 派单队列归档 —— 2026-09-20 运行记录（**重建**）', '#',
        '# ⚠ 本文件曾被我 17:55 那次运行**覆写**（当时脚本无条件写、移 0 个也写），158 条记录丢失。',
        '#   脚本已修（改为追加，见 dsh_queue_archive.py 内注释）。此处为**重建**，非原始记录。',
        '#',
        '# 重建方法：`_archive\\` 现有文件 − `dispatch_queue_archive_20260914.txt` 的 143 条 = 本集合',
        '# 自证：差集 %d 个，与 17:54 那次报告的移入数 158 %s' % (len(diff), '一致 ✅' if ok else '**不一致 ❌**'),
        '#',
        '# === 运行 2026-09-20 17:54:30（重建） | 队列 180 → 22 | 移入 %d ===' % len(diff)]
body += sorted(diff)
body += ['# === 运行 2026-09-20 17:55:05 | 移入 0（脚本已修为追加，此后不再覆写）===']

with io.open(NEW, 'w', encoding='utf-8') as f:
    f.write('\n'.join(body) + '\n')
print('\n重建清单已写 =', NEW, '（%d 行）' % len(body))
