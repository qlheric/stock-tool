# -*- coding: utf-8 -*-
"""探测新浪 hq A股 28-34 字段（时间/涨跌/涨跌幅位置）"""
import urllib.request

req = urllib.request.Request(
    "https://hq.sinajs.cn/list=sh000001,sh600519,sz000001",
    headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"},
)
text = urllib.request.urlopen(req, timeout=10).read().decode("gbk", "replace")
for line in text.splitlines():
    key, _, val = line.partition('="')
    parts = val.rstrip('";').strip().split(",")
    print(key.replace("var hq_str_", ""), "len=", len(parts))
    for i in range(28, len(parts)):
        print(f"   [{i}] = {parts[i]!r}")
    print()
