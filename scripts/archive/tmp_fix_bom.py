import io, os

p = r'G:\workagent1\claude_poll.ps1'
raw = open(p, 'rb').read()
print('BOM before:', raw[:3] == b'\xef\xbb\xbf', 'size', len(raw))
txt = raw.decode('utf-8-sig')
open(p, 'wb').write(txt.encode('utf-8-sig'))
raw = open(p, 'rb').read()
print('BOM after :', raw[:3] == b'\xef\xbb\xbf', 'size', len(raw))
print('has v1.6 口径:', '空闲计量硬口径' in raw.decode('utf-8-sig'))
print('has 证据行:', '空闲计时' in raw.decode('utf-8-sig'))
