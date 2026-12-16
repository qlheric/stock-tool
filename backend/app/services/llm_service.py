# -*- coding: utf-8 -*-
"""高等模型调用服务（第五步：嫁接高等模型每天实时改进化策略）。

数据源 = 中转站 llmapi.pro（本机直调，不走代理）：
- Claude：anthropic 格式（POST /v1/messages + x-api-key），模型 claude-sonnet-5 / claude-opus-5-5
- GPT：openai 格式（POST /v1/chat/completions + Bearer），模型 gpt-6-astra

key 从 `~/.dsh/.credentials.yaml` 的 refs 段读（不硬编码、不落库）。
2026-10-14 亲验：两模型均 status 200 返回正常。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from app.core.logging import get_logger

logger = get_logger("llm", "calc")

BASE_URL = "https://llmapi.pro"
CIYUAN_BASE_URL = "https://ciyuanweb.cn"   # 2026-12-07 老大拍板「以后只走词元」（anthropic-messages）
CIYUAN_CLAUDE_MODEL = "claude-opus-5-5"    # 词元 Claude 20x / Opus 5.5 专线
S4API_BASE_URL = "https://4sapi.com"   # 4sapi 备用接口（anthropic 原生，直充防订阅走完；函数内拼 /v1/messages）
CRED_PATH = os.path.join(os.path.expanduser("~"), ".dsh", ".credentials.yaml")

# 2026-11-03 老大拍板：4sapi 「直连 3 次失败后再走代理回试」。
# 实测依据：本机直连 4sapi.com:443 不通（TCP 连接超时），走系统代理才 200。
# 代理候选优先取 getproxies()（注册表/环境），取不到再探本机 Clash 惯例端口。
LOCAL_PROXY_FALLBACKS = (("127.0.0.1", 7897),)
_PROBE_TIMEOUT = 0.8


def _read_creds() -> dict[str, str]:
    """从 credentials.yaml 的 refs/records 段读平铺 key（只读，不打印值）。"""
    try:
        import yaml

        with open(CRED_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        out: dict[str, str] = {}
        for section in ("refs", "records"):
            recs = (data or {}).get(section, {})
            if isinstance(recs, dict):
                for name, val in recs.items():
                    if isinstance(val, str) and val:
                        out[name] = val
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("读 credentials 失败：%s", exc)
        return {}


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _post(url: str, headers: dict, payload: dict, timeout: int = 120) -> str | None:
    """POST JSON，返回响应文本；失败返回 None 并留痕。

    2026-11-12：llmapi.pro 加了 **UA 拦截**（默认 urllib UA 会被 Cloudflare 直接
    403 `error code: 1010`，gpt 因此整晚空）。实测同一请求换浏览器 UA 即通过
    （403→502，说明已过 CF 层）。故此处统一补浏览器 UA；调用方自带的 UA 优先。
    """
    hdrs = {"user-agent": _BROWSER_UA, **headers}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        logger.warning("模型调用 HTTP %s：%s", e.code, e.read().decode("utf-8", "replace")[:200])
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("模型调用失败：%s", exc)
        return None


def _tcp_alive(host: str, port: int) -> bool:
    """TCP 探测端口是否真的有监听（防把死代理当可用）。"""
    import socket

    sock = socket.socket()
    sock.settimeout(_PROBE_TIMEOUT)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _proxy_candidates() -> list[str]:
    """可用的代理 URL 候选（只返回 TCP 探测可达的），按优先级去重。

    ① getproxies()：Windows 注册表 / 环境变量里的系统代理；
    ② 本机 Clash 惯例端口（127.0.0.1:7897）——仅在探测可达时使用。
    两处都拿不到 ⇒ 返回空列表（调用方直接跳过代理回试，行为与改动前一致）。
    """
    from urllib.parse import urlsplit
    from urllib.request import getproxies

    out: list[str] = []
    seen: set[tuple[str, int]] = set()
    try:
        configured = getproxies()
    except Exception:  # noqa: BLE001
        configured = {}
    for key in ("https", "http"):
        url = configured.get(key)
        if not url:
            continue
        hostport = url.split("://")[-1].split("/")[0]
        host, sep, port = hostport.rpartition(":")
        if not sep:
            continue
        try:
            hp = (host, int(port))
        except ValueError:
            continue
        if hp in seen:
            continue
        seen.add(hp)
        if _tcp_alive(*hp):
            scheme = urlsplit(url).scheme or "http"
            out.append(f"{scheme}://{host}:{hp[1]}")
    for host, port in LOCAL_PROXY_FALLBACKS:
        if (host, port) in seen:
            continue
        seen.add((host, port))
        if _tcp_alive(host, port):
            out.append(f"http://{host}:{port}")
    return out


def _post_via_proxy(url: str, headers: dict, payload: dict, timeout: int = 120) -> str | None:
    """显式经代理 POST（不走全局 urlopen 补丁，避免被「直连优先」策略改回直连）。

    2026-11-03 新增：4sapi 直连在本机不通，而走系统代理 200 —— 这条通道专供
    `ask_claude` 在直连全败后回试。代理不可用则返回 None（不抛异常）。
    """
    body = json.dumps(payload).encode("utf-8")
    hdrs = {"user-agent": _BROWSER_UA, **headers}   # 同 _post：补浏览器 UA 过 CF
    for proxy in _proxy_candidates():
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
        req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
        try:
            with opener.open(req, timeout=timeout) as r:
                logger.info("模型调用经代理成功（proxy=%s）", proxy)
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            logger.warning("经代理模型调用 HTTP %s（proxy=%s）：%s", e.code, proxy,
                           e.read().decode("utf-8", "replace")[:200])
        except Exception as exc:  # noqa: BLE001
            logger.warning("经代理模型调用失败（proxy=%s）：%s", proxy, exc)
    return None


def _env_file_value(name: str) -> str:
    """从项目 `.env` 读一个键（只读、不打印值）。环境变量优先。"""
    val = os.environ.get(name, "").strip()
    if val:
        return val
    try:
        env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))), ".env")
        with open(env_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() == name:
                    return v.strip().strip('"').strip("'")
    except Exception as exc:  # noqa: BLE001
        logger.warning("读 .env 失败（%s）：%s", name, exc)
    return ""


def _ciyuan_key() -> str:
    """词元中转站 key（2026-12-07 老大配置；缺失则整条词元段自动跳过）。"""
    return _env_file_value("CIYUAN_CLAUDE_API_KEY")


def _claude_key() -> str:
    return _read_creds().get("LLMAPI_API_KEY", "")


def _s4api_claude_key() -> str:
    return _read_creds().get("S4API_CLAUDE_API_KEY", "")


def _gpt_key() -> str:
    return _read_creds().get("LLMAPI_GPT_API_KEY", "")


def _ask_claude_anthropic(base_url: str, key: str, prompt: str, model: str, max_tokens: int,
                          poster=_post) -> str:
    """anthropic 格式调 Claude；`poster` 决定直连还是走代理（2026-11-03 加）。"""
    if not key:
        return ""
    body = poster(
        f"{base_url}/v1/messages",
        {"content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"},
        {"model": model, "max_tokens": max_tokens,
         "messages": [{"role": "user", "content": prompt}]},
    )
    if not body:
        return ""
    try:
        data = json.loads(body)
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Claude 响应解析失败：%s", exc)
        return ""


def ask_claude(prompt: str, model: str = "claude-sonnet-5", max_tokens: int = 2000) -> str:
    """调 Claude：主 llmapi.pro → 备 4sapi（均 anthropic 格式）。失败返回空串。

    2026-10-22 老大令：claude 设两个接口，防 llm 订阅走完走不通，加 4sapi 直充作 fallback。
    亲验：4sapi 走 anthropic 格式（/v1/messages + x-api-key）status 200；openai 格式不通。
    """
    # 2026-12-07 老大拍板「以后只走词元」：词元优先（直连、anthropic-messages）。
    # 事故背景：12-04 21:35 claude 全空——4sapi 直连失败且代理未启动，旧链路整条放弃。
    # 词元段失败不抛异常，自然落回下方旧链路（llmapi.pro → 4sapi → 代理），避免单点故障。
    _wy_key = _ciyuan_key()
    if _wy_key:
        text = _ask_claude_anthropic(CIYUAN_BASE_URL, _wy_key, prompt, CIYUAN_CLAUDE_MODEL, max_tokens)
        if text:
            logger.info("模型调用经词元成功（base=%s model=%s）", CIYUAN_BASE_URL, CIYUAN_CLAUDE_MODEL)
            return text
        logger.warning("词元调用失败，回落旧链路（llmapi.pro → 4sapi → 代理）")

    text = _ask_claude_anthropic(BASE_URL, _claude_key(), prompt, model, max_tokens)
    if text:
        return text
    logger.info("llmapi.pro Claude 失败（订阅可能走完），fallback 到 4sapi 直充")
    # 4sapi 偶发 SSL EOF/连接超时，重试 3 次
    for attempt in range(1, 4):
        text = _ask_claude_anthropic(S4API_BASE_URL, _s4api_claude_key(), prompt, model, max_tokens)
        if text:
            return text
        logger.warning("4sapi 第 %d 次调用失败，重试", attempt)
    # 2026-11-03 老大拍板：直连全败后再走代理回试（本机直连 4sapi 不通、走代理 200）
    key = _s4api_claude_key()
    candidates = _proxy_candidates()
    if candidates:
        logger.info("4sapi 直连 3 次全败，改走代理回试（候选=%s）", candidates)
        for attempt in range(1, 3):
            text = _ask_claude_anthropic(
                S4API_BASE_URL, key, prompt, model, max_tokens, poster=_post_via_proxy
            )
            if text:
                return text
            logger.warning("4sapi 走代理第 %d 次失败，重试", attempt)
    else:
        logger.warning("4sapi 直连失败且无可用代理（候选为空），本条链路放弃")
    return ""


def _ask_gpt_openai(base_url: str, key: str, prompt: str, model: str, max_tokens: int,
                    poster=None) -> str:
    """openai 兼容 chat/completions 单次调用（直连或 poster 走代理）。失败返回空串。"""
    if not base_url or not key:
        return ""
    if poster is None:
        poster = _post
    body = poster(
        f"{base_url}/v1/chat/completions",
        {"content-type": "application/json", "authorization": f"Bearer {key}"},
        {"model": model, "max_tokens": max_tokens,
         "messages": [{"role": "user", "content": prompt}]},
    )
    if not body:
        return ""
    try:
        data = json.loads(body)
        return data["choices"][0]["message"].get("content", "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("GPT 响应解析失败：%s", exc)
        return ""


def _gpt_fallback_cfg() -> tuple[str, str, str]:
    """可选备用 GPT 槽位（2026-12-16）：GPT_FALLBACK_BASE_URL / GPT_FALLBACK_API_KEY / GPT_FALLBACK_MODEL。

    当前仓库**没有已实测可用的第二 GPT 端点** ⇒ 未配置时自动跳过（不编造通道）。
    配好 env 即可生效，不改代码。
    """
    return (_env_file_value("GPT_FALLBACK_BASE_URL").rstrip("/"),
            _env_file_value("GPT_FALLBACK_API_KEY"),
            _env_file_value("GPT_FALLBACK_MODEL"))


def ask_gpt(prompt: str, model: str = "gpt-6-astra", max_tokens: int = 2000) -> str:
    """调 GPT（openai 格式），返回文本；失败返回空串。

    2026-12-16 备用通道加固（Antigravity 交叉审计）：
      主通道直连重试 3 次 → 主通道走代理回试 2 次（与 ask_claude 同风格）→ 可选备用槽（env 配置才启用）。
    """
    key = _gpt_key()
    if key:
        for attempt in (1, 2, 3):
            text = _ask_gpt_openai(BASE_URL, key, prompt, model, max_tokens)
            if text:
                return text
            logger.warning("GPT 直连第 %d 次失败，重试", attempt)
        for attempt in (1, 2):
            text = _ask_gpt_openai(BASE_URL, key, prompt, model, max_tokens, poster=_post_via_proxy)
            if text:
                logger.info("GPT 经代理回试成功（第 %d 次）", attempt)
                return text
            logger.warning("GPT 走代理第 %d 次失败，重试", attempt)
    else:
        logger.warning("LLMAPI_GPT_API_KEY 缺失，GPT 主通道不可用")

    fb_base, fb_key, fb_model = _gpt_fallback_cfg()
    if fb_base and fb_key:
        logger.info("GPT 主通道全败，尝试备用槽（base=%s）", fb_base)
        for attempt in (1, 2):
            text = _ask_gpt_openai(fb_base, fb_key, prompt, fb_model or model, max_tokens)
            if text:
                logger.info("GPT 备用槽直连成功（第 %d 次）", attempt)
                return text
        text = _ask_gpt_openai(fb_base, fb_key, prompt, fb_model or model, max_tokens, poster=_post_via_proxy)
        if text:
            logger.info("GPT 备用槽经代理成功")
            return text
        logger.warning("GPT 备用槽也失败")
    else:
        logger.warning("GPT 无可用备用端点（GPT_FALLBACK_* 未配置）")
    return ""


def ask_both(prompt: str) -> dict[str, str]:
    """双模型交叉：Claude + GPT 各答一次，返回 {claude, gpt}。"""
    return {"claude": ask_claude(prompt), "gpt": ask_gpt(prompt)}
