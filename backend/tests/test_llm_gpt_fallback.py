# -*- coding: utf-8 -*-
"""GPT 通道加固单测（2026-12-16）：直连重试 3 次 → 代理回试 → 可选备用槽（未配置跳过）。"""
from __future__ import annotations

import json

from app.services import llm_service as llm

OK = json.dumps({"choices": [{"message": {"content": "hi"}}]})


def _wire(monkeypatch, post, proxy, cfg=("", "", ""), key="k"):
    monkeypatch.setattr(llm, "_gpt_key", lambda: key)
    monkeypatch.setattr(llm, "_gpt_fallback_cfg", lambda: cfg)
    monkeypatch.setattr(llm, "_post", post)
    monkeypatch.setattr(llm, "_post_via_proxy", proxy)


def test_direct_success_first_try(monkeypatch):
    calls = []

    def post(url, headers, payload, timeout=120):
        calls.append(url)
        return OK

    _wire(monkeypatch, post, lambda *a, **k: (_ for _ in ()).throw(AssertionError("proxy not expected")))
    assert llm.ask_gpt("x") == "hi"
    assert len(calls) == 1


def test_direct_retry_3_then_proxy(monkeypatch):
    calls = {"post": 0, "proxy": 0}

    def post(url, headers, payload, timeout=120):
        calls["post"] += 1
        return None

    def proxy(url, headers, payload, timeout=120):
        calls["proxy"] += 1
        return OK

    _wire(monkeypatch, post, proxy)
    assert llm.ask_gpt("x") == "hi"
    assert calls == {"post": 3, "proxy": 1}


def test_fallback_slot_used_when_primary_fails(monkeypatch):
    seen = []

    def post(url, headers, payload, timeout=120):
        seen.append(url)
        if url.startswith("https://fb.example"):
            return OK
        return None

    _wire(monkeypatch, post, lambda *a, **k: None, cfg=("https://fb.example", "fk", "gpt-fb"))
    assert llm.ask_gpt("x") == "hi"
    assert any(u.startswith("https://fb.example") for u in seen)


def test_no_fallback_configured_returns_empty(monkeypatch):
    _wire(monkeypatch, lambda *a, **k: None, lambda *a, **k: None, cfg=("", "", ""), key="")
    assert llm.ask_gpt("x") == ""
