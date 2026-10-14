"""探测腾讯 fqkline（前复权日K，HTTP 不封 IP）作为 K 线兜底源的可用性。"""
import json
import urllib.request

out = open(r"G:/workagent1/stock-tool/backend/scripts/_tx_kline_probe.txt", "w", encoding="utf-8")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


# 腾讯前复权日K（astock-skill §1.2）
try:
    raw = fetch("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600519,day,,,320,qfq")
    data = json.loads(raw)
    d = data.get("data", {}).get("sh600519", {})
    klines = d.get("qfqday") or d.get("day") or []
    out.write(f"腾讯fqkline OK: {len(klines)} 条, 最近3条:\n")
    for k in klines[-3:]:
        out.write(f"  {k}\n")
except Exception as exc:  # noqa: BLE001
    out.write(f"腾讯fqkline FAIL: {exc}\n")

# 腾讯实时行情（现有 spot 同源，再确认单股接口）
try:
    raw = fetch("https://qt.gtimg.cn/q=sh600519")
    text = raw.decode("gbk", errors="replace")
    out.write(f"腾讯qt实时: {text[:120]}\n")
except Exception as exc:  # noqa: BLE001
    out.write(f"腾讯qt实时 FAIL: {exc}\n")
out.close()
print("done")
