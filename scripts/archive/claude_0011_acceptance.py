# -*- coding: utf-8 -*-
"""0011 验收 · `GET /api/v1/heartbeat/overview`（派单 `20260924-0011`）

做两件事（**全程只读，不写库、不触发 lifespan**）：
  ① **真实接口读数**：直连真实路由，贴出 `realtime_alert` / `scheduler` / `news_flash`
     三块的实际返回 —— 这是「接口真的把这些数透出来了」的现场证据；
  ② **端到端验收**：构造「必然降级」的输入（白名单请求 2 只、行情源只回 1 只且**不抛异常**），
     证明 `degraded=true` 真能从 **HTTP 响应**里读出来，而不只是 service 层返回值对。

用法：
    cd G:\\workagent1\\stock-tool\\backend
    .venv\\Scripts\\python.exe -X utf8 scripts\\claude_0011_acceptance.py

⚠ **取证污染（2026-09-24 首次运行自曝，已修）**：首版第二步只 `patch(HB, "LOG_DIR")`，
但 `realtime_alert_service.logger` 的文件 handler 是在**模块 import 时**就绑定了真实
`LOG_DIR` 的 —— patch 那个常量对它**完全无效** ⇒ 构造出来的「假留痕」被**直写生产日志**
`stock-tool/logs/data-<today>.log`。首版两次运行共写入 2 行（`08:22:36` / `08:24:15`，
均带 mock 特征码 `999999`），使「今日秒级预警」在生产日志里**凭空多出两轮降级记录**。
⇒ 修法：**连 logger 一起换掉**（`patch(RA, "logger", <只挂内存 sink 的 logger>)`）。
⇒ 判据（真实 vs 自造）：`grep -c "任务结束: 秒级实时预警" logs/data-<today>.log`
   为 `0` ⇒ 调度器当日**未跑过**该 job ⇒ 该日志里任何心跳行都是**脚本自造**。
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.services import heartbeat_service as HB  # noqa: E402
from app.services import realtime_alert_service as RA  # noqa: E402

URL = "/api/v1/heartbeat/overview"
_LOG = "stocktool.data.realtime_alert"


def _call():
    """直连路由。**不进入 `with`** ⇒ 不触发 lifespan（不跑 start_scheduler、不写活性标记）。

    鉴权：`main.py:auth_middleware` 对 `/api/` 路径要求 `?token=` 或 `Authorization: Bearer`。
    口令**从 `settings` 现读**（即环境变量 / `.env` 里的值），**本脚本不打印其内容**。
    """
    r = TestClient(app).get(URL, params={"token": settings.access_token})
    return r.status_code, r.json()


def main() -> int:
    print("=" * 72)
    print("① 真实接口读数（采集刻 {}）".format(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    print("=" * 72)
    code, body = _call()
    print("HTTP {}".format(code))
    assert code == 200, body
    data = body["data"]
    print("as_of / trading_date = {} / {}".format(data["as_of"], data["trading_date"]))
    print()
    print("-- realtime_alert（本单新增块）--")
    print(json.dumps(data["realtime_alert"], ensure_ascii=False, indent=2))
    print("-- scheduler --")
    print(json.dumps(data["scheduler"], ensure_ascii=False))
    print("-- news_flash --")
    print(json.dumps(data["news_flash"], ensure_ascii=False))
    print("-- today_alerts --")
    print(json.dumps(data["today_alerts"], ensure_ascii=False))
    print()
    print("-- 既有字段未被破坏（契约外新增，不删不改原字段）--")
    print("alert_heartbeat_status = {} · 轮次数 = {} · jobs 数 = {} · today_log_checked = {}".format(
        data["alert_heartbeat_status"], len(data["alert_heartbeat"]),
        len(data["jobs"]), data["today_log_checked"]))
    if data["alert_heartbeat"]:
        print("最近一轮 = {}".format(json.dumps(data["alert_heartbeat"][-1], ensure_ascii=False)))

    print()
    print("=" * 72)
    print("② 端到端验收：构造「必然降级」的输入")
    print("=" * 72)
    print("构造：白名单请求 2 只（含 1 只必然取不到的 999999.SZ），"
          "行情源只回 1 只 **且不抛异常**")
    print("      —— 这正是 2026-09-23 秒级预警静默失效的真实形态")

    tmp = Path(tempfile.mkdtemp(prefix="hb0011_"))
    with mock.patch.object(
            RA, "build_watchlist",
            lambda db=None: {"codes": ["600000.SH", "999999.SZ"],
                             "stops": {"600000.SH": 1.0, "999999.SZ": 1.0},
                             "sources": {}}), \
        mock.patch(
            "app.collectors.tencent_quote_adapter.TencentQuoteAdapter.get_quotes",
            lambda self, syms: [{"symbol": "600000", "close": 10.0, "name": "浦发银行"}]), \
        mock.patch.object(HB, "LOG_DIR", tmp):

        # 直接跑一轮预警，把**本轮真实产出的日志行**抓下来
        import logging
        lines: list[str] = []

        class _Sink(logging.Handler):
            def emit(self, rec):
                lines.append(rec.getMessage())

        # ⚠ 必须**换掉整个 logger**（见文件头「取证污染」）：只 addHandler 不够 ——
        #   `RA.logger` 上那个**真实文件 handler** 照样会写生产日志。
        #   换后：只挂内存 sink ＋ propagate=False ⇒ 本轮留痕**只进内存**、生产日志零写入。
        sink_logger = logging.getLogger("claude0011.sink")
        sink_logger.handlers = [_Sink()]
        sink_logger.propagate = False
        sink_logger.setLevel(logging.INFO)
        with mock.patch.object(RA, "logger", sink_logger):
            out = RA.check_realtime_alerts(push=False)

        hb_line = next(m for m in lines if "心跳 realtime_alert" in m)
        print()
        print("源头返回值 = covered={} expected={} degraded={}".format(
            out["covered"], out["expected"], out["degraded"]))
        print("真实留痕行 = {}".format(hb_line))
        print("恒等式 degraded == (covered < expected) ? {}".format(
            out["degraded"] == (out["covered"] < out["expected"])))

        # 把这一行回灌给聚合层（写/读同构），再打**真实 HTTP 接口**
        (tmp / "data-{}.log".format(dt.date.today().isoformat().replace("-", ""))).write_text(
            "{},000 | INFO    | {} | {} | task_id=x\n".format(
                dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), _LOG, hb_line),
            encoding="utf-8")
        code2, body2 = _call()
        ra = body2["data"]["realtime_alert"]
        print()
        print("HTTP {} ⇒ 接口读出的 realtime_alert =".format(code2))
        print(json.dumps(ra, ensure_ascii=False, indent=2))
        ok = (code2 == 200 and ra["degraded"] is True
              and (ra["covered"], ra["expected"]) == (1, 2)
              and ra["degraded_criterion_consistent"] is True)
        print()
        print("=== 验收判定 ===")
        print("  {}".format("✅ 通过：degraded=true 确实能从 HTTP 响应读出，且判据同源"
                            if ok else "❌ 未通过"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
