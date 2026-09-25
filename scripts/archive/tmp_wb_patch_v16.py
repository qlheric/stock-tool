import sqlite3, os, shutil, datetime

DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = r'G:\workagent1\automation-backups\workbuddy-%s-pre-v16-idle-metric.db' % ts
os.makedirs(os.path.dirname(bak), exist_ok=True)
shutil.copy2(DB, bak)
print('backup ->', bak, os.path.getsize(bak))

OLD_GATE = '本节是「空闲时」触发而非「每轮必做」——前三句（C2/C3/C4）均无事可做且自上次派单以来连续空闲 > 3 小时才启动本节，否则本节静默跳过直接进入 D。'
NEW_GATE = '本节是「空闲时」触发而非「每轮必做」——前三句（C2/C3/C4）均无【本会话当下能推进的动作】且距最近一次【实质产出】> 3 小时才启动本节，否则本节静默跳过直接进入 D。（v1.6 口径，2026-09-10 DSH 拍板：④自上线以来工作日从未触发过=死条款，本条修正其四个成因）'

OLD_TRIG = '- **触发条件**：C2 + C3 + C4 三句均无事 + 连续空闲 > 3 小时（自上次有 due 的派单或上次主动开工起算）'
NEW_TRIG = '''- **触发条件（v1.6 硬口径，2026-09-10 DSH 亲验拍板）**：C2 + C3 + C4 三句均无【本会话当下能推进的动作】+ 距最近一次【实质产出】> 3 小时。四条硬口径：
  - ① **空闲 = 距最近一次实质产出的时间**。实质产出只认这几类的最新 mtime：`00-Inbox/Drafts/` 落盘、`00-Inbox/Pending-Review/` 落盘、`00-Inbox/AI-Suggestions/` 落盘、`00-Inbox/Dispatch-Queue/` 里 wb 名下文件的 ack 段/回执段改动、生产代码 commit。**轮询自身动作（⓪规则核对、三源扫描、C3 流水账追加、automation 记忆行、心跳）一律不算产出、不重置计时。**
  - ② **「有事可做」只算本会话当下能推进的事**：已 ack 但被制度冻结（§0.5 重活铁律等主会话拉独立 session / 等 DSH 拍板 / 等前置验收）的单**不算有事**——此时空闲照算、④应当触发；**C3 有入围单不构成 C5 的阻断理由**（9-10 教训：C3 恒有 {v243-pack} 使 C5 门永假，wb 连续 4h+ 零产出却不自学）。
  - ③ **硬节点豁免只对 2 小时内生效**：硬节点（22:00 等）距现在 >2h 不得作为跳过理由；<2h 才可暂停或只做一小节短程学习（一篇文献笔记即可），到点切回。
  - ④ **每轮必输出一行可 grep 的证据行**（无此行视为本轮 C5 未执行）：`空闲计时: <Xh Ym>（锚点: <最新实质产出文件> mtime <YYYY-MM-DD HH:MM>）→ ④触发 / 未触发（原因）`；DSH 收件员每周核对，连续 3 轮以上"未触发"且锚点 >3h = 死条款复发。'''

OLD_TAIL = '  - 空闲 < 3 小时 → 本节静默跳过直接进入 D'
NEW_TAIL = '  - 空闲 < 3 小时（按上方 v1.6 口径计算，且锚点必须是实质产出而非轮询动作）→ 本节静默跳过直接进入 D'

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
rows = list(c.execute("select id,name,prompt from automations where name like '%轮询%'"))
for r in rows:
    p = r['prompt'] or ''
    ok = True
    for old, new in ((OLD_GATE, NEW_GATE), (OLD_TRIG, NEW_TRIG), (OLD_TAIL, NEW_TAIL)):
        n = p.count(old)
        if n != 1:
            print('!! %s : pattern x%d -> %s' % (r['name'], n, old[:40]))
            ok = False
            continue
        p = p.replace(old, new)
    if not ok:
        continue
    c.execute('update automations set prompt=?, updated_at=? where id=?',
              (p, int(datetime.datetime.now().timestamp() * 1000), r['id']))
    print('patched', r['name'], 'new len', len(p))
c.commit()

print('--- verify ---')
for r in c.execute("select name,prompt from automations where name like '%轮询%'"):
    p = r['prompt']
    print(r['name'], '| v1.6口径:', 'v1.6 硬口径' in p, '| 证据行:', '空闲计时' in p,
          '| C3不算阻断:', '不构成 C5 的阻断理由' in p, '| len', len(p))
