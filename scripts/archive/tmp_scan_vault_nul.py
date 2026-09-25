import os, re

root = r'G:\Obsidian\AI_Project_Memory'
hits = []
for base, dirs, files in os.walk(root):
    if '.obsidian' in base:
        continue
    for fn in files:
        if not fn.endswith('.md'):
            continue
        p = os.path.join(base, fn)
        try:
            raw = open(p, 'rb').read()
        except OSError:
            continue
        n = raw.count(b'\x00')
        if n:
            ctx = []
            for m in re.finditer(b'\x00', raw):
                i = m.start()
                ctx.append(raw[i + 1:i + 14].decode('utf-8', errors='replace').replace('\n', ' '))
            hits.append((n, p.replace(root + '\\', ''), ctx))
hits.sort(reverse=True)
print('files with NUL:', len(hits), 'total NUL:', sum(h[0] for h in hits))
for n, p, ctx in hits:
    print('  x%d  %s' % (n, p))
    print('        after-NUL text: %s' % ' | '.join(ctx[:4]))
