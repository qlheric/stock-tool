# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""三件「已拍板却未销项」的源件补销项（记录即真相），并借此修掉我自己那条假警报的根因。

## 我的错（2026-09-20 第 14 轮，报给老大的假警报）
我报「低分位口径文字待拍悬着、属我漏报」—— **实际老大已拍「按推荐来」，且已派单 `20260920-1005`（已 done）**，
决策件 `knowledge/decisions/2026-09-20-lowdecile-decile-is-inert.md` 的 `ref:` 行**明写了源件路径**。
**错因**：我只查了「有没有派单」，**没查 `knowledge/decisions/` 决策记录**（sweeper 的 prompt 里恰好要求去那儿防重复）。

## 本脚本做两件
1. 给三件源件**补销项段**（引用决策件 + 拍板原文），把「待拍」改为「已拍板·已销项」；
2. 走 `safe-append-dsh.py`（随件 EOL、写后四项判据），不手搓追加。
"""
from __future__ import annotations

import io
import os
import subprocess
import sys

PY = r'G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe'
SAFE = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts\2026-09-17-safe-append-dsh.py'
VAULT = r'G:\Obsidian\AI_Project_Memory'
SUG = os.path.join(VAULT, '00-Inbox', 'AI-Suggestions')

ITEMS = [
    ('2026-09-20-面板前视性幸存者偏差-dsh.md',
     '2026-09-20-panel-point-in-time-universe.md', '老大 2026-09-20 拍板「**甲案**」'),
    ('2026-09-20-时点宇宙无偏预期-dsh.md',
     '2026-09-20-grayscale-expectation-downgrade.md', '老大 2026-09-20 拍板「**拍甲**」'),
    ('2026-09-20-口径三旋钮与q惰性-dsh.md',
     '2026-09-20-lowdecile-decile-is-inert.md', '老大 2026-09-20 拍板「**按推荐来**」'),
]

for src, dec, verdict in ITEMS:
    body = f"""
---

## ✅ 销项（DSH · 2026-09-20 20:2x · **补记：本件待拍早已拍板，源件此前未销项**）

- **裁决**：{verdict}。
- **决策件（权威）**：`01-Projects/Active/stock-tool/knowledge/decisions/{dec}`
- **为什么现在才写**：我（DSH）**第 14 轮核台账时只查了"有没有派单"，没查 `knowledge/decisions/` 决策记录**，
  据此向老大报了一条**假的"悬空待拍"**。**这是我的错**：sweeper 的 prompt 里恰好写着「列待拍前先检索 `knowledge/decisions/` 防重复」，
  我没照做。⇒ 本段即补销项，并已把「决策记录」纳入我的待拍检出器（见 `stock-tool/scripts/dsh_open_decisions.py`）。
- **本件的"待拍"标记由此作废**：以下正文中的「待拍板」仅为**历史原貌**，**不代表当前仍开放**。
"""
    tmp = os.path.join(os.environ.get('TEMP', '.'), '_selloff_%s.md' % src[:20])
    io.open(tmp, 'w', encoding='utf-8').write(body)
    r = subprocess.run([PY, '-X', 'utf8', SAFE, os.path.join(SUG, src), tmp,
                        '--eol', 'auto', '--label', '销项:' + src[:24]],
                       capture_output=True, text=True, encoding='utf-8')
    ok = '✅ 四项判据全过' in (r.stdout or '')
    print('  %s %s' % ('✅' if ok else '❌', src))
    if not ok:
        print('     ', (r.stdout or '')[-400:], (r.stderr or '')[-200:])
    os.remove(tmp)
