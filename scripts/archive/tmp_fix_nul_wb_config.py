import shutil, datetime, re, os

p = r'G:\Obsidian\AI_Project_Memory\02-Agents\workbuddy\config.md'
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = p + '.bak-nul-%s' % ts
shutil.copy2(p, bak)
raw = open(p, 'rb').read()
n = raw.count(b'\x00')
fixed = raw.replace(b'\x00', b'0')
open(p, 'wb').write(fixed)
raw2 = open(p, 'rb').read()
print('backup', bak)
print('NUL before', n, '-> after', raw2.count(b'\x00'))
print('size', len(raw), '->', len(raw2))
for m in re.finditer(r'0\d-Knowledge|0\d-Inbox|0\d-Agents|0\d-Scoreboard', raw2.decode('utf-8')):
    pass
print('ok: file decodes as utf-8 ->', bool(raw2.decode('utf-8')))
