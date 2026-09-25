import os

p = r'G:\Obsidian\AI_Project_Memory\02-Agents\workbuddy\config.md'
raw = open(p, 'rb').read()
print('size', len(raw), 'BOM', raw[:3] == b'\xef\xbb\xbf')
print('NUL count', raw.count(b'\x00'))
ctrl = {}
for b in raw:
    if b < 9 or (13 < b < 32):
        ctrl[b] = ctrl.get(b, 0) + 1
print('ctrl bytes', ctrl)
try:
    raw.decode('utf-8')
    print('utf-8 decode OK')
except UnicodeDecodeError as e:
    print('utf-8 decode FAIL', e)
