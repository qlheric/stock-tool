import os, datetime, re

base = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data')
kws = ['动脑轮询', '空闲自学', '能力缺口', '派单队列轮询', '第④句', '改进项', '协作机会']
out = []
cutoff = datetime.datetime.now() - datetime.timedelta(days=4)
for root, dirs, files in os.walk(base):
    for fn in files:
        p = os.path.join(root, fn)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if st.st_size == 0 or st.st_size > 60 * 1024 * 1024:
            continue
        if datetime.datetime.fromtimestamp(st.st_mtime) < cutoff:
            continue
        try:
            raw = open(p, 'rb').read()
        except OSError:
            continue
        hits = []
        for kw in kws:
            b = kw.encode('utf-8')
            i = raw.find(b)
            n = raw.count(b)
            if n:
                hits.append((kw, n, i))
        if hits:
            out.append((p.replace(base, ''), st.st_size, hits))

out.sort(key=lambda x: -sum(h[1] for h in x[2]))
for p, sz, hits in out[:25]:
    print('%s  (%d bytes)' % (p, sz))
    print('   ', ', '.join('%s x%d' % (k, n) for k, n, i in hits))
