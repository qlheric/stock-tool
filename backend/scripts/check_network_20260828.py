# -*- coding: utf-8 -*-
"""网络状态检查：各数据源连通性 + DNS + 服务健康"""
import socket
import time
import urllib.request

HOSTS = [
    ("百度(公网基准)", "https://www.baidu.com"),
    ("新浪行情 hq.sinajs.cn", "https://hq.sinajs.cn/list=sh000001"),
    ("新浪指数 spot", "https://finance.sina.com.cn"),
    ("腾讯行情 qt.gtimg.cn", "https://qt.gtimg.cn/q=sh000001"),
    ("腾讯K线 web.ifzq.gtimg.cn", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000001,day,,,5,qfq"),
    ("东财概念 push2delay", "https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=1&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:3+f:!50&fields=f12"),
    ("乐咕 legulegu.com", "https://legulegu.com"),
    ("akshare(新浪日K)", "https://finance.sina.com.cn"),
]

print(f"检查时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
for name, url in HOSTS:
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"})
        with urllib.request.urlopen(req, timeout=8) as r:
            body = r.read(200)
        dt_ = (time.time() - t0) * 1000
        status = "OK" if r.status == 200 else f"HTTP {r.status}"
        print(f"  {name}: {status} ({dt_:.0f}ms) 返回{len(body)}B")
    except Exception as e:
        dt_ = (time.time() - t0) * 1000
        print(f"  {name}: FAIL ({dt_:.0f}ms) {type(e).__name__}: {str(e)[:90]}")

print()
print("--- DNS 解析 ---")
for host in ["hq.sinajs.cn", "qt.gtimg.cn", "push2delay.eastmoney.com", "legulegu.com"]:
    try:
        ips = socket.gethostbyname_ex(host)
        print(f"  {host}: {ips[2][:3]}")
    except Exception as e:
        print(f"  {host}: FAIL {e}")

print()
print("--- 服务健康(8765) ---")
try:
    import urllib.request as u

    with u.urlopen("http://127.0.0.1:8765/api/v1/health", timeout=5) as r:
        print("  service:", r.status, r.read(80).decode("utf-8", "replace"))
except Exception as e:
    print("  service FAIL:", e)
