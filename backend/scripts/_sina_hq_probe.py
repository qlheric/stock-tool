"""探测新浪实时行情接口（美股/港股/外汇）字段格式。"""
import urllib.request

out = open(r"G:/workagent1/stock-tool/backend/scripts/_sina_hq_probe.txt", "w", encoding="utf-8")


def fetch(codes):
    url = "https://hq.sinajs.cn/list=" + codes
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://finance.sina.com.cn/",
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("gbk", errors="replace")


for codes, label in [
    ("gb_$dji,gb_$ixic,gb_$inx", "美股指数"),
    ("hkHSI,hkHSCEI", "港股指数"),
    ("fx_susdcny,fx_seurusd", "汇率(新浪fx)"),
]:
    try:
        out.write(f"== {label} ==\n{fetch(codes)}\n\n")
    except Exception as exc:  # noqa: BLE001
        out.write(f"{label} FAIL: {exc}\n\n")
out.close()
print("done")
