import shutil, datetime, re

targets = [
    r'G:\Obsidian\AI_Project_Memory\02-Agents\doubao\config.md',
    r'G:\Obsidian\AI_Project_Memory\02-Agents\deepseek\config.md',
]
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
for p in targets:
    raw = open(p, 'rb').read()
    n = raw.count(b'\x00')
    if not n:
        print('no NUL', p)
        continue
    bak = p + '.bak-nul-%s' % ts
    shutil.copy2(p, bak)
    fixed = raw.replace(b'\x00', b'0')
    open(p, 'wb').write(fixed)
    txt = open(p, 'rb').read().decode('utf-8')
    print('%s : NUL %d -> %d ; backup %s ; utf8 ok' % (p.split('\\')[-2] + '/' + p.split('\\')[-1], n, txt.count('\x00'), bak.split('\\')[-1]))
