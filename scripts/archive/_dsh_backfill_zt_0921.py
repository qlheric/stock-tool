# -*- coding: utf-8 -*-
"""DSH 2026-09-22: 补采 2026-09-21 官方涨停四池（幂等 upsert）。

用法: cd G:\\workagent1\\stock-tool\\backend
      .\\.venv\\Scripts\\python.exe -X utf8 scripts\\_dsh_backfill_zt_0921.py
"""
import os
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
# 让 `app` 包可导入（脚本在 backend/scripts 下，sys.path[0] 是脚本目录）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.fetch_zt_service import update_zt_pools  # noqa: E402

res = update_zt_pools('2026-09-21')
print('补采结果:', res)
