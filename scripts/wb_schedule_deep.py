import sqlite3, os, sys, datetime, glob

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
c = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row


def ts(v):
    return datetime.datetime.fromtimestamp(v / 1000).strftime('%m-%d %H:%M:%S') if v else '—'


print('=== 停摆嫌疑：两个 next_run 停滞在过去的 automation ===')
for nm in ('每日17:00工作小结', '每周一17:00团队周战报', '每日22:00团队战报(终版)', '每日22:00战报生成-WorkBuddy'):
    r = c.execute('select id,name,status,rrule,next_run_at from automations where name=?', (nm,)).fetchone()
    if not r:
        print('  未找到:', nm); continue
    st = c.execute('select last_run_at,last_error,running,running_conversation_id from automation_runtime_state where automation_id=?', (r['id'],)).fetchone()
    n = c.execute('select count(*) from automation_runs where automation_id=?', (r['id'],)).fetchone()[0]
    last = c.execute('select max(created_at) from automation_runs where automation_id=?', (r['id'],)).fetchone()[0]
    print('  %-28s status=%-8s rrule=%s' % (r['name'], r['status'], r['rrule']))
    print('      next=%s | runtime.last_run=%s | 历史 run=%d 次 | 最近 run=%s | err=%s' % (
        ts(r['next_run_at']), ts(st['last_run_at']) if st else '—', n, ts(last), (st['last_error'] if st else None) or '无'))

print('\n=== 对应的产物是否存在于 vault（判断"是否真没产出"）===')
import os as _os
root = r'G:\Obsidian\AI_Project_Memory'
pats = [('工作小结', '**/*工作小结*'), ('周战报', '**/*周战报*'), ('日战报/战报', '**/score-*.md')]
for label, pat in pats:
    hits = sorted(glob.glob(_os.path.join(root, pat), recursive=True))[-4:]
    print('  %-10s 最近文件:' % label)
    for h in hits:
        print('     %s  (mtime %s)' % (_os.path.relpath(h, root), datetime.datetime.fromtimestamp(_os.path.getmtime(h)).strftime('%m-%d %H:%M')))

print('\n=== 22:00 战报 automation 双份情况（一 PAUSED 一 ACTIVE 是否有冲突）===')
for r in c.execute("select name,status,rrule,next_run_at,model_id,owner_status from automations where name like '%战报%'"):
    print('  %-30s %-8s %-40s next=%s model=%s owner=%s' % (
        r['name'], r['status'], r['rrule'], ts(r['next_run_at']), r['model_id'], r['owner_status']))
