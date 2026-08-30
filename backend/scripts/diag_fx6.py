"""临时脚本：打印外汇列名的精确字节。"""
import akshare as ak

df = ak.fx_spot_quote()
for c in df.columns:
    print(f"repr: {repr(c)} | hex: {[hex(ord(ch)) for ch in c]}")
