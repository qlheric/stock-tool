# -*- coding: utf-8 -*-
"""一次性：用新的源链采今日（09-22）板块行情入库（DSH 2026-09-22 19:4x）。"""
import os
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + r'\..\stock-tool\backend')
sys.path.insert(0, r'G:\workagent1\stock-tool\backend')

from app.services.concept_service import update_concept_boards  # noqa: E402

print('结果:', update_concept_boards())
