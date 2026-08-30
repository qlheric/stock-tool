# -*- coding: utf-8 -*-
"""探测腾讯 qt 与新浪 hq 的指数/个股字段布局（备用源解析用）"""
import urllib.request

print("== 腾讯 qt: sh000001, sz399001 ==")
req = urllib.request.Request(
    "https://qt.gtimg.cn/q=sh000001,sz399001", headers={"User-Agent": "Mozilla/5.0"}
)
text = urllib.request.urlopen(req, timeout=10).read().decode("gbk", "replace")
for line in text.splitlines():
    key, _, val = line.partition('="')
    parts = val.rstrip('";').strip().split("~")
    print(f"TX {key.replace('v_','')} nfields={len(parts)}")
    for i in [1, 2, 3, 4, 5, 6, 30, 31, 32, 33, 34, 36, 37]:
        if i < len(parts):
            print(f"   [{i}] = {parts[i]!r}")
    print()

print("== 新浪 hq: sh000001(指数), sh600519(个股) ==")
req2 = urllib.request.Request(
    "https://hq.sinajs.cn/list=sh000001,sh600519",
    headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"},
)
text2 = urllib.request.urlopen(req2, timeout=10).read().decode("gbk", "replace")
for line in text2.splitlines():
    key, _, val = line.partition('="')
    parts = val.rstrip('";').strip().split(",")
    print(f"SINA {key.replace('var hq_str_','')} nfields={len(parts)}")
    for i in range(min(12, len(parts))):
        print(f"   [{i}] = {parts[i]!r}")
    print()
