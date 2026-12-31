"""Optional desk talk written by Claude.

Claude writes speech only. Prices, scores, weights and fills are computed elsewhere and never
pass through a model. With no ANTHROPIC_API_KEY, or if a call fails, the rule-based sentence
that was going to be said anyway is used instead.

The key is read on the server (environment, or a .env file next to this one) and is never sent
to the browser. NO_CLAUDE=1 turns every API call off, key or no key, and .env is then not even read.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

SYSTEM = ("You voice one employee on the floor of a small paper-trading hedge fund in a pixel-art game. "
          "Stay in character. Reply with one or two short spoken sentences and nothing else: no disclaimer, "
          "no markdown, no quotation marks. Use only the numbers you are given, exactly as given, and never invent one.")
DEFAULT_MODEL = "claude-sonnet-5-6"
_cache: dict[tuple, str] = {}
_lock = threading.Lock()


def _env(name: str) -> str:
    v = os.environ.get(name, "").strip()
    f = Path(__file__).with_name(".env")
    if not v and f.exists():
        for line in f.read_text().splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name and not line.lstrip().startswith("#"):
                v = val.strip().strip("'\"")
    return v


def off() -> bool:
    return os.environ.get("NO_CLAUDE", "").strip().lower() in ("1", "true", "yes")


def enabled() -> bool:
    return not off() and bool(_env("ANTHROPIC_API_KEY"))


def _post(body: dict, key: str, timeout: float) -> dict:
    req = urllib.request.Request(
        os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages",
        data=json.dumps(body).encode(), method="POST",
        headers={"content-type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def line(persona: str, situation: str, fallback: str, cache: bool = True, timeout: float = 10.0) -> str:
    """One or two sentences for `persona` about `situation`. Returns `fallback` whenever Claude is off or fails."""
    key = "" if off() else _env("ANTHROPIC_API_KEY")
    if not key:
        return fallback
    ck = (persona, situation)
    if cache and ck in _cache:
        return _cache[ck]
    body = {"model": _env("CLAUDE_MODEL") or DEFAULT_MODEL, "max_tokens": 1024, "system": SYSTEM,
            "output_config": {"effort": "low"},
            "messages": [{"role": "user", "content": f"You are {persona}.\n{situation}\nSay it in your own voice."}]}
    try:
        try:
            msg = _post(body, key, timeout)
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            body.pop("output_config")                 # older models do not take an effort setting
            msg = _post(body, key, timeout)
        if msg.get("stop_reason") not in ("end_turn", "stop_sequence"):
            return fallback                           # refused or cut off: say the plain line
        text = " ".join(" ".join(b["text"] for b in msg.get("content", []) if b.get("type") == "text").split())
        if not text or len(text) > 320:
            return fallback
    except Exception:
        return fallback
    if cache:
        with _lock:
            _cache[ck] = text
            if len(_cache) > 2000:
                _cache.clear()
    return text
