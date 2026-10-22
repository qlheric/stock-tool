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
S4API_BASE_URL = "https://4sapi.com"   # 4sapi 备用接口（anthropic 原生，直充防订阅走完；函数内拼 /v1/messages）
CRED_PATH = r"C:\Users\38628\.dsh\.credentials.yaml"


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


def _post(url: str, headers: dict, payload: dict, timeout: int = 120) -> str | None:
    """POST JSON，返回响应文本；失败返回 None 并留痕。"""
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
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


def _claude_key() -> str:
    return _read_creds().get("LLMAPI_API_KEY", "")


def _s4api_claude_key() -> str:
    return _read_creds().get("S4API_CLAUDE_API_KEY", "")


def _gpt_key() -> str:
    return _read_creds().get("LLMAPI_GPT_API_KEY", "")


def _ask_claude_anthropic(base_url: str, key: str, prompt: str, model: str, max_tokens: int) -> str:
    """anthropic 格式调 Claude（llmapi.pro 主接口）。"""
    if not key:
        return ""
    body = _post(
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
    return ""


def ask_gpt(prompt: str, model: str = "gpt-6-astra", max_tokens: int = 2000) -> str:
    """调中转站 GPT（openai 格式），返回文本；失败返回空串。"""
    key = _gpt_key()
    if not key:
        logger.warning("LLMAPI_GPT_API_KEY 缺失，GPT 不可用")
        return ""
    body = _post(
        f"{BASE_URL}/v1/chat/completions",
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


def ask_both(prompt: str) -> dict[str, str]:
    """双模型交叉：Claude + GPT 各答一次，返回 {claude, gpt}。"""
    return {"claude": ask_claude(prompt), "gpt": ask_gpt(prompt)}
