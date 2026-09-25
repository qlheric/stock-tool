# -*- coding: utf-8 -*-
"""验证: 文件日志(按天)在当前环境是否可写 + 昨日日志最后写入时间"""
import os, glob, datetime as dt

print("== A. 新进程写一条 data 日志 ==")
from app.core.logging import get_logger
log = get_logger("diag_probe", "data")
log.info("diag_probe 写入测试 %s", dt.datetime.now().isoformat(timespec="seconds"))
print("已写入，检查文件大小...")
import time; time.sleep(0.5)
for p in sorted(glob.glob(os.path.join(r"G:\workagent1\stock-tool\logs", "data-20260828.log"))):
    st = os.stat(p)
    print(f"{os.path.basename(p)} size={st.st_size} mtime={dt.datetime.fromtimestamp(st.st_mtime)}")

print()
print("== B. 昨日 data 日志最后 3 行(看写入停在哪) ==")
p27 = r"G:\workagent1\stock-tool\logs\data-20260827.log"
with open(p27, encoding="utf-8", errors="replace") as f:
    lines = f.readlines()
for line in lines[-3:]:
    print(line.rstrip()[:160])
