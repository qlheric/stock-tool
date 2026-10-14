"""探测腾讯 qt.gtimg.cn 指数+个股实时格式（2s 滚动用）。"""
import urllib.request

out = open(r"G:/workagent1/stock-tool/backend/scripts/_qt_probe.txt", "w", encoding="utf-8")


def fetch(codes):
    url = "https://qt.gtimg.cn/q=" + ",".join(codes)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("gbk", errors="replace")


text = fetch(["sh000001", "sz399001", "sz399006", "sh000300", "sh600519", "sz000001"])
out.write(text)
# 解析验证：拆字段看索引
for line in text.splitlines():
    if '="' not in line:
        continue
    key = line.split("=")[0].replace("v_", "")
    val = line.split('="')[1].rstrip('";')
    parts = val.split("~")
    out.write(f"\n== {key} 字段数={len(parts)} ==\n")
    for i, p in enumerate(parts[:40]):
        out.write(f"  [{i}] {p}\n")
out.close()
print("done")
