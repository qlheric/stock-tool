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


# 推送去重：同一天同标题只推一次（内存 TTL；调度/API 重复触发/misfire 补跑不重复推送）
import datetime as _dt
import time as _time

_PUSH_DEDUP_SEC = 6 * 3600
_push_cache: dict[str, float] = {}


def push_message(title: str, content: str) -> dict:
    """向所有已配置渠道推送（企微 + 个人微信）。返回 {渠道: 是否成功}。

    去重：同一天相同 title 6 小时内只推送一次，避免调度与 API 重叠、
    双进程、misfire 补跑等造成的重复微信轰炸。
    """
    key = f"{_dt.date.today()}:{title}"
    now = _time.time()
    if _push_cache.get(key, 0) > now - _PUSH_DEDUP_SEC:
        logger.info("推送去重跳过（同日同标题）: %s", title)
        return {"deduped": True}
    results = {
        "wecom": _wecom(title, content),
        "pushplus": _pushplus(title, content),
        "serverchan": _serverchan(title, content),
        "wxpusher": _wxpusher(title, content),
    }
    sent = [k for k, v in results.items() if v]
    if sent:
        _push_cache[key] = now
        logger.info("推送成功（%s）: %s", "+".join(sent), title)
    else:
        logger.info("未配置任何推送渠道或全部失败: %s", title)
    return results
