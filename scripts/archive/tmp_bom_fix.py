import sys, os

def fix(path):
    raw = open(path, 'rb').read()
    had = raw[:3] == b'\xef\xbb\xbf'
    txt = raw.decode('utf-8-sig')
    open(path, 'wb').write(txt.encode('utf-8-sig'))
    now = open(path, 'rb').read()[:3] == b'\xef\xbb\xbf'
    print('%-46s BOM %s -> %s | bytes %d | NUL %d' % (
        os.path.basename(path), had, now, len(open(path, 'rb').read()), open(path, 'rb').read().count(b'\x00')))

for p in sys.argv[1:]:
    fix(p)
