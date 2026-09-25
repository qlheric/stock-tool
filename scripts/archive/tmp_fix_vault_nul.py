import os, shutil, datetime

ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')

# 1) UTF-16 file -> UTF-8
p = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Pending-Review\2026-09-09-2110-archive-scan-dsh-diff.md'
raw = open(p, 'rb').read()
shutil.copy2(p, p + '.bak-utf16-%s' % ts)
for enc in ('utf-16', 'utf-16-le', 'utf-16-be'):
    try:
        t = raw.decode(enc)
        print('decoded with', enc, 'chars', len(t), 'NUL after decode:', t.count('\x00'))
        break
    except UnicodeDecodeError as e:
        print(enc, 'fail', e)
open(p, 'w', encoding='utf-8', newline='').write(t)
raw2 = open(p, 'rb').read()
print('now size', len(raw2), 'NUL', raw2.count(b'\x00'), 'head:', raw2[:60])

# 2) doubao files: NUL -> '0'
targets = [
    r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue\20260909-1810-doubao-ui20-p2-spec.md',
    r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue\20260908-2215-doubao-score-feedback.md',
    r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue\20260907-0909-doubao-e3-dashboard-design.md',
    r'G:\Obsidian\AI_Project_Memory\00-Inbox\AI-Suggestions\2026-09-08-score-feedback-doubao.md',
]
for p in targets:
    raw = open(p, 'rb').read()
    n = raw.count(b'\x00')
    shutil.copy2(p, p + '.bak-nul-%s' % ts)
    open(p, 'wb').write(raw.replace(b'\x00', b'0'))
    print('fixed %s : NUL %d -> %d' % (os.path.basename(p), n, open(p, 'rb').read().count(b'\x00')))
