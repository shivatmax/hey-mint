# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Gemini's generateContent over plain HTTPS (urllib), for Mint Lite's dictation: the google-genai SDK is ~70 MB that
Lite would keep for good after one Gemini dictation, and a dictation needs only "audio in, text out". The same keys (with
their failover, gemini_keys.py), the same models, the same request the SDK sends. The full Mint keeps using the SDK."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.request

from mint.core import gemini_keys

log = logging.getLogger("mint.core.gemini_rest")

class GeminiError(RuntimeError):
    """A Gemini call that failed, with what kind: no_key, busy (429), refused (401/403), network, other."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def final_kind(kinds: list[str]) -> str:
    """What to tell the user, from what every attempt (each model, each key) came to. Busy if any was rate-limited (a
    key works, just not now), else no key, else a safety block (a model answered), else refused if any attempt was
    refused (fixing the key is what helps), then network, then other."""
    kinds = [k for k in kinds if k]
    for kind in ("busy", "no_key", "blocked", "refused", "network", "other"):
        if kind in kinds:
            return kind
    return "other"


BASE = "https://generativelanguage.googleapis.com/v1beta/models/"
TIMEOUT = 60.0              # one request
BUDGET = 150.0              # one generate() at most, over every model and both keys


def _body(parts: list) -> bytes:
    """parts: strings and (mime type, bytes) pairs -> the request body."""
    out = []
    for part in parts:
        if isinstance(part, str):
            out.append({"text": part})
        else:
            mime, data = part
            out.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}})
    return json.dumps({"contents": [{"role": "user", "parts": out}], "generationConfig": {"temperature": 0}}).encode()


def _text(answer: dict) -> str:
    try:
        parts = answer["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        reason = (answer.get("promptFeedback") or {}).get("blockReason") if isinstance(answer, dict) else ""
        raise GeminiError("blocked", f"no answer{f' ({reason})' if reason else ''}")
    return "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))


def generate(parts: list, models: list[str]) -> tuple[str, str]:
    """First model that answers -> (text, model); RuntimeError when none does. A key that is out of quota or refused is set
    aside and the call goes to the other key (gemini_keys)."""
    body = _body(parts)
    deadline = time.monotonic() + BUDGET
    last: Exception | None = None
    kinds: list[str] = []
    for model in models:
        tried = set()
        while time.monotonic() < deadline:
            try:
                env, key = gemini_keys.pick("llm", model)
            except KeyError:
                raise GeminiError("no_key", "no Gemini key is set") from None
            tried.add(env)
            request = urllib.request.Request(f"{BASE}{model}:generateContent", data=body, method="POST", headers={
                "Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(request, timeout=min(TIMEOUT, max(1.0, deadline - time.monotonic()))) as reply:
                    return _text(json.loads(reply.read().decode())), model
            except GeminiError as error:
                last = error                                # (a safety block: not a network problem)
            except urllib.error.HTTPError as error:
                detail = ""
                try:
                    detail = error.read().decode()[:300]
                except Exception:
                    pass
                invalid = error.code == 400 and ("api_key_invalid" in detail.lower() or "api key not valid" in detail.lower())
                kind = "busy" if error.code == 429 else "refused" if (error.code in (401, 403) or invalid) else "other"
                last = GeminiError(kind, f"{error.code} {error.reason} {detail}")
            except Exception as error:
                last = GeminiError("network", f"{type(error).__name__}: {error}")
            kinds.append(getattr(last, "kind", "other"))
            log.info("%s: %s", model, str(last)[:120])
            if gemini_keys.failed(env, last, model) and len(tried) < len(gemini_keys.keys()):
                continue                                    # the other key, for this model
            break
    raise GeminiError(final_kind(kinds), f"no Gemini model answered: {str(last)[:160]}")


def peek(parts: list, model: str, timeout: float = 6.0) -> str:
    """ONE request with the key that is preferred now, for display-only previews: no retry, no second key, and it never
    touches the keys' state (no gemini_keys.failed / bench), so an error here can't affect the real transcription.
    Raises on any error."""
    _, key = gemini_keys.pick("llm", model)                   # (a read: nothing is changed)
    request = urllib.request.Request(f"{BASE}{model}:generateContent", data=_body(parts), method="POST", headers={
        "Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return _text(json.loads(reply.read().decode()))
    except urllib.error.HTTPError as error:
        raise GeminiError("busy" if error.code == 429 else "other", f"{error.code} {error.reason}") from None
