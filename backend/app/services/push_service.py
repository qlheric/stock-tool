"""多渠道消息推送服务：企业微信 + 个人微信（PushPlus / Server酱 / WxPusher）。

设计：
- 手机微信接收：任一渠道配置即生效（.env 配置），多渠道可并存（都推）
- 与局域网/同一路由无关：推送是服务器主动 HTTPS 出站，手机只需联网收消息
- 各渠道独立 try/except，单个失败不影响其他；失败记日志
- 调用方统一 push_message(title, content)，渠道选择自动完成
"""
import requests

from app.core.logging import get_logger

logger = get_logger("push", "data")


def _settings():
    from app.core.config import settings

    return settings


def _pushplus(title: str, content: str) -> bool:
    """PushPlus：微信扫码绑定后获得 token（https://www.pushplus.plus）。"""
    token = _settings().pushplus_token
    if not token:
        return False
    try:
        resp = requests.post(
            "https://www.pushplus.plus/send",
            json={"token": token, "title": title[:99], "content": content},
            timeout=10,
        )
        data = resp.json()
        ok = data.get("code") == 200
        if not ok:
            logger.warning("PushPlus 返回异常: %s", data)
        return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("PushPlus 推送失败: %s", exc)
        return False


def _serverchan(title: str, content: str) -> bool:
    """Server酱（ServerChan Turbo）：微信服务号接收（https://sct.ftqq.com）。"""
    key = _settings().serverchan_key
    if not key:
        return False
    try:
        resp = requests.post(
            f"https://sctapi.ftqq.com/{key}.send",
            data={"title": title[:99], "desp": content},
            timeout=10,
        )
        data = resp.json()
        ok = data.get("code") == 0
        if not ok:
            logger.warning("Server酱返回异常: %s", data)
        return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("Server酱推送失败: %s", exc)
        return False


def _wxpusher(title: str, content: str) -> bool:
    """WxPusher：微信扫码关注后获得 appToken/uid（https://wxpusher.zjiecode.com）。"""
    token = _settings().wxpusher_token
    uid = _settings().wxpusher_uid
    if not token:
        return False
    try:
        payload = {
            "appToken": token,
            "content": f"{title}\n{content}",
            "contentType": 1,
            "summary": title[:99],
        }
        if uid:
            payload["uids"] = [uid]
        resp = requests.post("https://wxpusher.zjiecode.com/api/send/message", json=payload, timeout=10)
        data = resp.json()
        ok = data.get("code") == 1000
        if not ok:
            logger.warning("WxPusher 返回异常: %s", data)
        return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("WxPusher 推送失败: %s", exc)
        return False


def _wecom(title: str, content: str) -> bool:
    """企业微信群机器人 Webhook。"""
    webhook = _settings().wecom_webhook
    if not webhook:
        return False
    try:
        resp = requests.post(
            webhook,
            json={"msgtype": "text", "text": {"content": f"【{title}】\n{content}"}},
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("企业微信推送失败: %s", exc)
        return False


# 推送去重：同一天 + 同标题 + **同内容** 只推一次。
#   2026-09-29 DSH（老大 10:2x 报「不到半小时收到两条一模一样的实时止损预警」）：
#   原实现是**内存** TTL、键只含「同日+标题」⇒ 两个缺陷：
#     ① 进程重启即失忆 ⇒ 重复推送（09-29 我 09:55 reload 后立刻重推一条；今早 08:19 宿主重启同理）；
#     ② 键不含内容 ⇒ 换了另一只票触发的**真实新告警**会被误判「重复」而**漏推**（更危险）。
#   ⇒ 改为：状态**落盘**（跨重启有效）＋ 键加**内容哈希**（同内容当天只推一次；内容变了照推）。
import datetime as _dt
import hashlib as _hashlib
import json as _json
import os as _os
import re as _re
import time as _time
from pathlib import Path as _Path

_PUSH_DEDUP_SEC = 26 * 3600  # 键里已含日期 ⇒ 覆盖到次日即可，不会压掉明天
_push_cache: dict[str, float] = {}
# 生产默认落点（改动前是硬编码；此处仅改名，值逐字节不变）。
_DEFAULT_PUSH_CACHE_FILE = _Path(__file__).resolve().parents[3] / "data" / "push_dedup.json"


def _push_cache_file() -> _Path:
    """去重状态落点：**环境变量 `PUSH_DEDUP_FILE` 优先**，未设时 = 生产默认（逐字节不变）。

    为什么可注入（2026-10-02 P1 单 §二.1）：测试跑 `push_message` 会经此把测试键写进**生产**
    `data/push_dedup.json`，之后同日同标题的**真实**告警被误判「重复」而漏推（吃钱族）。
    测试侧由 `tests/conftest.py` 的 autouse fixture 设 `PUSH_DEDUP_FILE` 指到 tmp；生产不设 ⇒ 原路径。
    """
    override = _os.environ.get("PUSH_DEDUP_FILE")
    return _Path(override) if override else _DEFAULT_PUSH_CACHE_FILE


def _load_push_cache() -> dict[str, float]:
    """读落盘的去重状态（失败按空处理，绝不因它挡住推送）。"""
    try:
        path = _push_cache_file()
        if path.exists():
            raw = _json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): float(v) for k, v in raw.items()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("推送去重状态读取失败（按空处理）: %s", exc)
    return {}


def _save_push_cache(cache: dict[str, float]) -> None:
    """写回去重状态（只留 3 天，防文件无限增长；失败只告警）。"""
    try:
        path = _push_cache_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        keep = {k: v for k, v in cache.items() if v > _time.time() - 3 * 86400}
        path.write_text(_json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("推送去重状态落盘失败（不影响推送）: %s", exc)


# 「固定标题 + 变化内容」类调用方的**易变字段**：抹平成 <ts> 再算哈希。
#   为什么必须剔：2026-09-29 事故——实时止损预警的正文含「取数当刻」、每 2 分钟变一次，
#   直接对内容取哈希 ⇒ 键每次都不同 ⇒ 去重彻底失效（每 tick 一条）。剔时间戳后，
#   同一条告警当天只推一次；标的/数值真变时正文随之变化 ⇒ 键变 ⇒ 照推。
_VOLATILE_RE = _re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?")


def content_dedup_suffix(content: str) -> str:
    """内容去重后缀（sha1 前 12 位）：**算哈希前先剔除易变字段（now_s/时间戳）**。

    用法：`push_message(title, content, dedup_suffix=content_dedup_suffix(content))`
    —— 适用「标题固定、内容随标的/数值变化」的调用方（如 D1 门槛呈报）；
    **报表类**（早盘宝/盘尾宝/复盘）继续用默认的「同日+标题」，不要传本函数。
    """
    stable = _VOLATILE_RE.sub("<ts>", content or "")
    return _hashlib.sha1(stable.encode("utf-8")).hexdigest()[:12]


_STREAK_DAYS = 7   # 同一告警连续出现 N 个自然日 ⇒ 降为周报（2026-12-10 b25）
_DEFAULT_STREAK_FILE = _Path(__file__).resolve().parents[3] / "data" / "alert_streak.json"


def _streak_file() -> _Path:
    """告警连续状态落点（`ALERT_STREAK_FILE` 可注入，供测试隔离；生产不设 = 默认路径）。"""
    override = _os.environ.get("ALERT_STREAK_FILE")
    return _Path(override) if override else _DEFAULT_STREAK_FILE


def _load_streak() -> dict:
    try:
        p = _streak_file()
        if p.exists():
            raw = _json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
    except Exception as exc:  # noqa: BLE001
        logger.warning("告警连续状态读取失败（按空处理）: %s", exc)
    return {}


def _should_downgrade(title: str) -> bool:
    """同一告警连续 ≥ `_STREAK_DAYS` 个自然日 ⇒ 之后只在**周一**推，其余日只记日志。

    背景（2026-12-10 b25）：融资融券/质押/概念三条告警连续推了一个多月没人处理，
    其中两条盯的是**已废弃的数据源**（上游停更 824 天 / 无业务消费方）。
    根子是「告警没有失效即静默机制」⇒ 数据源死了会永久每天骚扰。
    本函数只对 `kind="alert"` 的推送生效（业务日报/早盘宝/盘尾宝不受影响）。
    """
    today = _dt.date.today()
    state = _load_streak()
    rec = state.get(title) or {}
    if rec.get("last") == today.isoformat():
        return bool(rec.get("downgraded", False))
    yesterday = (today - _dt.timedelta(days=1)).isoformat()
    count = int(rec.get("count", 0)) + 1 if rec.get("last") == yesterday else 1
    downgraded = count >= _STREAK_DAYS and today.weekday() != 0   # 0 = 周一
    state[title] = {"count": count, "last": today.isoformat(), "downgraded": downgraded}
    try:
        f = _streak_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(_json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("告警连续状态写入失败: %s", exc)
    return downgraded


def push_message(title: str, content: str, dedup_suffix: str | None = None, kind: str = "notice") -> dict:
    """向所有已配置渠道推送（企微 + 个人微信）。返回 {渠道: 是否成功}。

    去重：同一天 + 同标题 + **同内容** 只推一次（状态**落盘** ⇒ 跨进程重启仍有效），
    避免调度与 API 重叠、双进程、misfire 补跑、**服务重启**造成的重复微信轰炸；
    内容变化（新的告警对象/新数值）不受去重影响，照常推送。

    `dedup_suffix`（2026-10-02 派单 §A3）：**标题固定、内容变化**的调用方必须传它，
    否则当天只有第一条能送达（其余被「同日+标题」误判为重复而漏推）。两种口径：
      · 按标的：`dedup_suffix="+".join(sorted(ts_codes))` —— 止损/持仓类按标的去重更合理；
      · 按内容：`dedup_suffix=content_dedup_suffix(content)` —— 无标的可依时分键（已剔时间戳）。
    **不传 = 维持「同日+标题」原语义**（报表类逐字节不变）。
    """
    global _push_cache
    if not _push_cache:
        _push_cache = _load_push_cache()
    # 2026-09-29 事故（老大 13:0x 报「实时止损预警每 2 分钟发一次」）：
    #   同日我把键从「同日+标题」改成「同日+标题+**内容哈希**」⇒ 而实时预警的**内容每 2 分钟都在变**
    #   （含当时数值/时刻）⇒ 哈希每次不同 ⇒ **去重彻底失效、变成每 tick 一条**。
    #   ⇒ 恢复「同日+标题」语义（＝该预警原本"每天一条"的口径）；
    #   **保留落盘**（跨重启不再重推 —— 这是本次唯一保留下来的有效收益）。
    #   教训：改去重键 = 改所有调用方的送达语义 ⇒ **必须先量调用方内容是否稳定**。
    key = f"{_dt.date.today()}:{title}"
    if dedup_suffix:
        key = f"{key}:{dedup_suffix}"
    now = _time.time()
    if _push_cache.get(key, 0) > now - _PUSH_DEDUP_SEC:
        logger.info("推送去重跳过（同日同标题）: %s", title)
        return {"deduped": True}
    # 2026-12-10（b25）：告警连续 ≥7 天 ⇒ 降为周报（仅 kind="alert" 的调用方受影响）
    if kind == "alert" and _should_downgrade(title):
        logger.info("告警已连续 ≥%d 天，降级为周报（今日非周一，仅记日志）: %s", _STREAK_DAYS, title)
        return {"downgraded": True}
    results = {
        "wecom": _wecom(title, content),
        "pushplus": _pushplus(title, content),
        "serverchan": _serverchan(title, content),
        "wxpusher": _wxpusher(title, content),
    }
    sent = [k for k, v in results.items() if v]
    if sent:
        _push_cache[key] = now
        _save_push_cache(_push_cache)
        logger.info("推送成功（%s）: %s", "+".join(sent), title)
    else:
        logger.info("未配置任何推送渠道或全部失败: %s", title)
    return results
