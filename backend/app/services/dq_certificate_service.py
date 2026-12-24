# -*- coding: utf-8 -*-
"""数据合格证书服务（A8 · P0-DQ）。

做什么：调用既有数据健康尺 `G:\\workagent1\\scripts\\dsh_data_health_check.py --json`
（P0-1 的成品尺，2026-10-10 DSH 建；只读全库），把结果整理成一张「数据合格证书」：
- 落 JSON 文件 `logs/dq_certificates/dq_cert_<date>.json`
- 落 DB 表 `dq_certificate`（见 models/dq_certificate.py）
- 返回 {cert_date, passed, summary, ...} 供调度日志/回执引用

口径（照 2026-10-10 决策件 §P0-1 收口）：
- A 字段级整列空缺 / C 重复行 / E 缺日 ⇒ 真缺陷（passed=False）
- B 同码两种后缀：**只算「是否缺陷」为真的**（同日取值相同）；其余只作提示
- 量具自身失败（rc 非 0/1，或 JSON 解析不了）⇒ passed=False（"量具坏了要能看见"）
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from app.core.config import LOG_DIR, PROJECT_ROOT
from app.core.logging import get_logger

logger = get_logger("dq_certificate", "calc")

_HEALTH_SCRIPT = PROJECT_ROOT.parent / "scripts" / "dsh_data_health_check.py"
REPRO_CMD = "python G:/workagent1/scripts/dsh_data_health_check.py --json"


# 2026-12-22 老大拍板「降」：concept_board / concept_member 属低价值数据
# （只被自己的 /api/v1/concept 路由读，无任何策略/进化/前端消费；东财 push2 源长期不可达）
# ⇒ E_缺日 命中这两张表**不计真缺陷**，只记「已知低价值残留」。
LOW_VALUE_MISSING_TABLES = frozenset({"concept_board", "concept_member"})

# 2026-12-25：strategy_evolution_replay 的「缺日」是**设计性滞后**，不是缺陷：
# 回放样本要等 fwd5（5 个交易日后）标签到期才写（见 scripts/dsh_replay_daily_increment.py 文档），
# 故最新 ~5 个交易日天然缺；实测 12-24 面板可用截面只到 12-17（每天 21:40 追 1 天）。
# ⇒ 该表的 E_缺日 归「E_缺日_设计滞后」，不计 defects。
DESIGN_LAG_TABLES = frozenset({"strategy_evolution_replay"})

# 2026-12-25 老大拍板「降」：pledge_profile 上游 trade_date 停在 2024-09-06（外部源不再更新、
# 2/10 覆盖），修不了 ⇒ 该表的 E_缺日 归「E_缺日_外部源停更」，不计 defects。
STALE_SOURCE_TABLES = frozenset({"pledge_profile"})


def summarize(findings: dict) -> dict:
    """把健康尺的 findings 归并成「真缺陷计数 + passed」纯函数（可单测）。"""
    f = findings or {}
    a = f.get("A_整列空缺") or []
    b_all = f.get("B_同码两种后缀") or []
    b_def = [x for x in b_all if isinstance(x, dict) and x.get("是否缺陷")]
    c = f.get("C_重复行") or []
    e_all = f.get("E_缺日") or []
    e_low = [x for x in e_all if isinstance(x, dict) and str(x.get("表") or "") in LOW_VALUE_MISSING_TABLES]
    e_lag = [x for x in e_all if isinstance(x, dict) and str(x.get("表") or "") in DESIGN_LAG_TABLES]
    e_stale = [x for x in e_all if isinstance(x, dict) and str(x.get("表") or "") in STALE_SOURCE_TABLES]
    e_missing = [x for x in e_all if x not in e_low and x not in e_lag and x not in e_stale]
    e_hint = f.get("E_整表无数据(提示)") or []
    d = f.get("D_非空率") or []
    counts = {
        "A_整列空缺": len(a),
        "B_同码后缀_确证缺陷": len(b_def),
        "B_同码后缀_提示": len(b_all) - len(b_def),
        "C_重复行": len(c),
        "E_缺日": len(e_missing),
        "E_缺日_低价值忽略": len(e_low),
        "E_缺日_设计滞后": len(e_lag),
        "E_缺日_外部源停更": len(e_stale),
        "E_整表无数据_提示": len(e_hint),
        "D_非空率_行": len(d),
    }
    defects = len(a) + len(b_def) + len(c) + len(e_missing)
    residuals = {
        "A_整列空缺": a[:20], "B_同码后缀_确证缺陷": b_def[:20],
        "C_重复行": c[:20], "E_缺日": e_missing[:20],
        "E_缺日_低价值忽略": e_low[:20],
        "E_缺日_设计滞后": e_lag[:20],
        "E_缺日_外部源停更": e_stale[:20],
    }
    return {"defects": defects, "counts": counts, "residuals": residuals, "passed": defects == 0}


# 2026-12-16 21:00 实跑：健康尺 >300s 被 TimeoutExpired 掐断（02:30 手动跑 233s，21:12 已超 300s）
# ⇒ 证书变成 passed=False/defects=0 的假红（工具没跑完）。超时放宽到 900s（约 15 分钟）。
HEALTH_TIMEOUT_S = 900


def run_health_check(timeout: int = HEALTH_TIMEOUT_S) -> tuple[int, dict | None, str]:
    """执行既有数据健康尺（只读子进程）。返回 (returncode, parsed_json_or_None, stderr_tail)。

    timeout 默认 HEALTH_TIMEOUT_S=900s（2026-12-16：原 300s 在 21:00 实跑中超时，证书失真）。
    """
    script = Path(_HEALTH_SCRIPT)
    if not script.exists():
        return 2, None, f"数据健康尺不存在: {script}"
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(script), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
        out = r.stdout or ""
        i = out.find("{")
        data = json.loads(out[i:]) if i >= 0 else None
        return r.returncode, data, (r.stderr or "")[-500:]
    except Exception as exc:  # noqa: BLE001
        logger.warning("数据健康尺执行失败: %s", exc)
        return 2, None, repr(exc)[:500]


def _cert_dir() -> Path:
    d = Path(LOG_DIR) / "dq_certificates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_dq_certificate(cert_date: str = "") -> dict:
    """生成当日数据合格证书（文件 + DB）。返回证书 dict。"""
    from app.core.database import SessionLocal
    from app.models.dq_certificate import DqCertificate

    cert_date = cert_date or dt.date.today().isoformat()
    rc, data, err = run_health_check()
    findings = (data or {}).get("findings") or {}
    summary = summarize(findings)
    # 量具自身失败（脚本缺失/JSON 解析失败/退出码异常）⇒ 不算合格
    tool_ok = bool(data) and rc in (0, 1)
    passed = bool(tool_ok and summary["passed"])
    created_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cert = {
        "cert_date": cert_date,
        "passed": passed,
        "tool_ok": tool_ok,
        "rc": rc,
        "tool_error": "" if tool_ok else (err or "health check output unparsable"),
        "summary": {"defects": summary["defects"], "counts": summary["counts"]},
        "residuals": summary["residuals"],
        "repro_cmd": REPRO_CMD,
        "created_at": created_at,
    }
    out_path = _cert_dir() / f"dq_cert_{cert_date}.json"
    out_path.write_text(json.dumps(cert, ensure_ascii=False, indent=1), encoding="utf-8")

    db = SessionLocal()
    try:
        row = db.query(DqCertificate).filter(DqCertificate.cert_date == cert_date).first()
        if row is None:
            row = DqCertificate(cert_date=cert_date)
            db.add(row)
        row.passed = passed
        row.checks_json = json.dumps({"rc": rc, "tool_ok": tool_ok, "summary": cert["summary"]},
                                     ensure_ascii=False)[:20000]
        row.residuals_json = json.dumps(cert["residuals"], ensure_ascii=False)[:60000]
        row.repro_cmd = REPRO_CMD
        row.created_at = created_at
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("数据合格证书写库失败: %s", exc)
    finally:
        db.close()
    logger.info("数据合格证书 %s: passed=%s defects=%s rc=%s", cert_date, passed, summary["defects"], rc)
    return cert
