import re, sys

sys.stdout.reconfigure(encoding='utf-8')
t = open(r'G:\workagent1\logs\claude_poll.log', encoding='utf-8', errors='replace').read()
stamps = re.findall(r'=== \[([\d\-: ]+)\] claude poller 输出（exit=(\d+)，(\d+) 字符）', t)
print('claude_poll.log 完成轮次共 %d 轮：' % len(stamps))
for s, e, c in stamps:
    print('  轮次结束 %s | exit %s | 输出 %s 字符' % (s, e, c))
