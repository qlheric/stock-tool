import json, os, datetime

p = os.path.expanduser('~/.dsh/timer-agent/jobs.json')
d = json.load(open(p, encoding='utf-8'))
jobs = d if isinstance(d, list) else d.get('jobs', [])
print('jobs:', len(jobs))
for j in jobs:
    print('---')
    print('name:', j.get('name'), '| kind:', j.get('kind'), '| cron:', (j.get('schedule') or {}).get('cron'))
    pr = j.get('prompt') or ''
    if pr:
        print('prompt len', len(pr))
        print(pr[:300].replace('\n', ' '))
