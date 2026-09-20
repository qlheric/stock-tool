"""⚠️ 已弃用（2026-09-13 老大令）—— **不要再调用本模块**。

老大原话：「以后只通过 push+ 推送即可，不要微信端那个了，push+很稳定。放弃掉微信端」
弃用依据（DSH 实测）：本模块（dsh-weixin / ilink Bot）在夜间哨兵侧 **6/6 全部返回 False、
从未成功送达过一次**；而 PushPlus（`settings.pushplus_token`，`.env:15`）一直正常
⇒ 用户实际收到的**一直是 PushPlus**。
替代：`app.services.push_service.push_message(title, content)`。
保留本文件仅为**可回滚**（规则 12 只归档不删除）；全仓已无任何活调用点（2026-09-13 已清）。
原始说明见文件末尾「原始 docstring」段。
"""

import base64
import json
import random
import re
import urllib.request
import uuid as _uuid
from pathlib import Path

from app.core.logging import get_logger

logger = get_logger("weixin", "data")

DEFAULT_BASE_URL = "https://ilinkai.weixin.qq.com"
PROTOCOL_VERSION = "2.4.6"
CLIENT_VERSION = (2 << 16) | (4 << 8) | 6

# DSH 配置固定在用户目录（C:\Users\38628\.dsh）。⚠️ 不能用 Path.home()——服务由 watchdog(SYSTEM)
# 拉起，SYSTEM 身份的 Path.home() 指向 systemprofile，找不到 .dsh → 微信Bot读不到 token/state
# → "未配置/未配对"失败。故硬编码用户目录绝对路径，保证服务进程也能读到（修复 09:15 定时任务微信Bot失败）。
_DSH_HOME = Path(r"C:\Users\38628\.dsh")
_STATE_FILE = _DSH_HOME / "dsh-weixin" / "state.json"
_CRED_FILE = _DSH_HOME / ".credentials.yaml"
_BOT_PKG = _DSH_HOME / "profiles" / "web" / "node_modules" / "@local" / "dsh-weixin" / "package.json"


def _bot_agent() -> str:
    """bot_agent 需与 DSH @local/dsh-weixin 插件一致（iLink 校验），从插件 package.json 读版本号。

    插件升级版本时此处自动跟随；读不到则兜底固定值，避免因版本变化再次失联。
    """
    try:
        ver = json.loads(_BOT_PKG.read_text(encoding="utf-8")).get("version", "0.3.0")
        return f"DSH/{ver}"
    except Exception:  # noqa: BLE001
        return "DSH/0.3.0"


def _random_wechat_uin() -> str:
    """与插件 protocol.randomWechatUin 一致：iLink 期望 base64(十进制字符串)，而非裸十进制。"""
    val = random.getrandbits(32)
    return base64.b64encode(str(val).encode("utf-8")).decode("utf-8")


def _read_credential(key: str) -> str:
    """从 DSH .credentials.yaml 读取指定 key 的值。

    注意：.credentials.yaml 的 key 行带前导空格（在 refs 区块下），不能用 ^ 锚定行首；
    用"key + 冒号 + 空格"非锚定匹配（key 在全文件唯一）。
    """
    try:
        text = _CRED_FILE.read_text(encoding="utf-8")
        m = re.search(rf"{re.escape(key)}:\s*(\S+)", text)
        return m.group(1).strip() if m else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取凭据 %s 失败: %s", key, exc)
        return ""


def _read_state() -> dict:
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取 dsh-weixin state 失败: %s", exc)
        return {}


def _send_text(base_url: str, token: str, to_user: str, text: str) -> bool:
    """向微信用户主动发送文本（ilink bot sendmessage，与 @local/dsh-weixin protocol.js 对齐）。"""
    body = {
        "msg": {
            "from_user_id": "",
            "to_user_id": to_user,
            "client_id": f"dsh-weixin-{_uuid.uuid4()}",
            "message_type": 2,
            "message_state": 2,
            "item_list": [{"type": 1, "text_item": {"text": text}}],
        },
        "base_info": {"channel_version": PROTOCOL_VERSION, "bot_agent": _bot_agent()},
    }
    headers = {
        "content-type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "X-WECHAT-UIN": _random_wechat_uin(),
        "iLink-App-Id": "bot",
        "iLink-App-ClientVersion": str(CLIENT_VERSION),
        "Authorization": f"Bearer {token}",
    }
    url = f"{base_url}/ilink/bot/sendmessage"
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read().decode("utf-8")
            ok = resp.status == 200
            if ok:
                try:
                    obj = json.loads(data)
                    if obj.get("ret") not in (None, 0):
                        logger.warning("微信Bot返回 ret=%s: %s", obj.get("ret"), str(obj.get("errmsg"))[:200])
                        ok = False
                except Exception:  # noqa: BLE001
                    pass
            if ok:
                logger.info("微信Bot推送成功（%d 字符）", len(text))
            else:
                logger.warning("微信Bot推送返回 HTTP %s: %s", resp.status, data[:200])
            return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("微信Bot推送失败: %s", exc)
        return False


def push_weixin(text: str) -> bool:
    """向用户微信主动推送一条消息（agent 提醒用）。

    读取 DSH 已配对的 bot token 与 owner 用户；未配对/未配置则静默跳过（返回 False），
    不影响项目主流程。多行 text 会自动按字符拆段发送（对齐 protocol.js）。
    """
    state = _read_state()
    to_user = state.get("settings", {}).get("ownerUserId", "")
    base_url = (state.get("account") or {}).get("baseUrl", "") or DEFAULT_BASE_URL
    token = _read_credential("DSH_WEIXIN_BOT_TOKEN")
    if not to_user or not token:
        logger.info("微信Bot未配置/未配对，跳过主动推送")
        return False
    # 拆分超长文本（微信单条限制，与 protocol.js splitText 一致）
    limit = 3800
    chunks = [text[i : i + limit] for i in range(0, len(text), limit)] or [text]
    results = [_send_text(base_url, token, to_user, c) for c in chunks]
    return any(results)


# ── 原始 docstring（溯源用）──
"""DSH 微信 Bot 主动推送服务（ilink 通道）。

区分角色：
- 本服务（weixin_service）＝ **agent 主动提醒用户** 的通道，通过 DSH 已配对的微信 Bot
  （ilinkai.weixin.qq.com · DSH_WEIXIN_BOT_TOKEN）直接给用户微信发消息。
- push_service（PushPlus 等）＝ **项目自动推送**（每日复盘/早盘宝/尾盘宝/进化告警等）。

两者独立并存：需要"我（agent）主动叮嘱某件事"时用本服务；项目常规自动提醒走 push_service。

依赖：DSH 运行时已配对（`~/.dsh/dsh-weixin/state.json`）+ 凭据
（`~/.dsh/.credentials.yaml` 的 DSH_WEIXIN_BOT_TOKEN）。未配对/未配置则跳过（不 crash）。
"""