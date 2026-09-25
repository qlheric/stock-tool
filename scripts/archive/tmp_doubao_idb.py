import os, re, glob

base = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', 'IndexedDB')
files = []
for d in os.listdir(base):
    p = os.path.join(base, d)
    if os.path.isdir(p):
        files += glob.glob(os.path.join(p, '*'))
kws = ['DSH派单队列轮询', '动脑轮询', '空闲自学', '派单队列轮询']
for f in files:
    try:
        if os.path.getsize(f) > 80 * 1024 * 1024:
            continue
        raw = open(f, 'rb').read()
    except OSError:
        continue
    for kw in kws:
        b = kw.encode('utf-8')
        for m in re.finditer(re.escape(b), raw):
            s = max(0, m.start() - 600)
            e = min(len(raw), m.end() + 900)
            seg = raw[s:e].decode('utf-8', errors='replace')
            print('==== %s | %s @%d ====' % (f.replace(base, ''), kw, m.start()))
            print(re.sub(r'[\x00-\x08\x0b-\x1f]+', ' | ', seg))
            print()
