# -*- coding: utf-8 -*-
"""独立进程生成 8-28 复盘缓存（隔离内存，避免拖垮服务进程）"""
import json
import time
from pathlib import Path

from app.core.config import DATA_DIR

t0 = time.time()
from app.services.report_service import generate_report

print(f"开始生成 8-28 复盘 [{time.strftime('%H:%M:%S')}]", flush=True)
report = generate_report(date="2026-08-28")
p = Path(DATA_DIR) / "reports" / "daily_2026-08-28.json"
p.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
print(f"完成: {p} {p.stat().st_size} bytes [{time.time()-t0:.0f}s]", flush=True)
