# -*- coding: utf-8 -*-
"""数据合格证书模型（A8 · P0-DQ · 2026-10-10 老大拍板「设」）。

判据：**先证明数据/量具干净，再谈任何正负收益结论**（knowledge/decisions/2026-10-10-…）。
每天由 `job_daily_check` 调 `dq_certificate_service.run_dq_certificate()` 产出；
证书 JSON 同时落 `logs/dq_certificates/dq_cert_<date>.json`，DB 存一份便于审计/引用。
"""
from sqlalchemy import Boolean, Column, Integer, String, Text

from app.core.database import Base


class DqCertificate(Base):
    """某日的数据合格证书（一天一条；重跑覆盖当天）。"""

    __tablename__ = "dq_certificate"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cert_date = Column(String(10), nullable=False, index=True)   # 证书日期 YYYY-MM-DD
    passed = Column(Boolean, nullable=False, default=False)      # 是否合格（真缺陷=0 且量具未坏）
    checks_json = Column(Text, default="")                       # 各类检查计数（A/B/C/D/E）
    residuals_json = Column(Text, default="")                    # 已知残留/缺陷明细（截断）
    repro_cmd = Column(Text, default="")                         # 复算命令
    created_at = Column(String(20), default="")                  # 生成时间 YYYY-MM-DD HH:MM:SS
