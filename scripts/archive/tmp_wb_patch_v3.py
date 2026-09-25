import sqlite3, os, shutil, datetime, sys

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = r'G:\workagent1\automation-backups\workbuddy-%s-pre-v3-dispatch-discipline.db' % ts
shutil.copy2(DB, bak)
print('backup ->', bak, os.path.getsize(bak))

V3 = '''### C0. 执行纪律 v3 · 即到即办（2026-09-10 23:1x DSH 落 · 老大"今晚全员加班·不要等待·即可派发"）

（每轮**最先**读本节，再走 ⓪→A→B→C→C2→C3→C4→C5→D。）

1. **即到即办，不等不攒**：本轮看到 pending / 已 ack 未 done 的单，**立即开工**——不等下一个定时点、不等主会话、不等 DSH 催办。
2. **允许并发**：一轮内可同时推进多张单（重活仍按 §0.5 移交主会话，但**移交动作本身要当场做完**：写中间产物 + 红灯提醒 + 回执写明主会话开工时刻），取消"一轮一张"限制。
3. **轮询间隔已提速**：DSH 已把你的两条 automation 从「每小时」调到「**每 15 分钟**」（rrule=FREQ=MINUTELY;INTERVAL=15），A/B 保持错峰。**这是"平台类员工无法被外部秒级唤醒"的补偿手段**——你们平台不开放外部唤醒（点将台烽火台设计结论：统一收发信规矩、不统一打铃方式），所以把打铃频率提高 + 到点即办。
4. **派单响应目标**：从我落盘到你 ack ≤ 15 分钟；到开工（有中间产物）≤ 30 分钟。
5. **不烧额度**：无 pending 就静默退出，不做多余模型动作（事件驱动比轮询省钱，轮询每次起会话本身是成本）。

'''

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
rows = list(c.execute("select id,name,prompt from automations where name like '%轮询%'"))
for r in rows:
    p = r['prompt'] or ''
    if '执行纪律 v3' in p:
        print('skip (already v3):', r['name']); continue
    anchor = '### D. 无活静默退出'
    n = p.count(anchor)
    if n != 1:
        print('!! anchor x%d in %s' % (n, r['name'])); continue
    p = p.replace(anchor, V3 + anchor)
    c.execute('update automations set prompt=?, updated_at=? where id=?',
              (p, int(datetime.datetime.now().timestamp() * 1000), r['id']))
    print('patched', r['name'], 'len', len(p))
c.commit()

print('--- verify ---')
for r in c.execute("select name,prompt,rrule from automations where name like '%轮询%'"):
    print(' ', r['name'], '| v3:', '执行纪律 v3' in r['prompt'], '| rrule', r['rrule'], '| len', len(r['prompt']))
