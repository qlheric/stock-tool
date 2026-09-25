import re

p = r'G:\Obsidian\AI_Project_Memory\02-Agents\workbuddy\config.md'
raw = open(p, 'rb').read()
for m in re.finditer(b'\x00', raw):
    i = m.start()
    print('offset', i)
    print('   before:', raw[max(0, i - 90):i].decode('utf-8', errors='replace').replace('\n', ' | '))
    print('   after :', raw[i + 1:i + 90].decode('utf-8', errors='replace').replace('\n', ' | '))
