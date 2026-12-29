# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Keys and passwords kept out of Mint's own logs (tools.log, mint.log).

The shapes are screen_memory.scrubbed's (see its comments for the limits: a secret with no label, prefix or shape is
kept). Added here, for logs: JSON-escaped text, any "password: value" line, a value named like a secret in a tool's
arguments, and what was typed into a field the arguments call a password, key, token or code field.

Masked before cutting to length, on a bounded amount of text. Whatever goes wrong, the part is left out, never
written as it was. screen_memory is imported on first use.
"""

from __future__ import annotations

import json
import re

MASK = "•••"
LEFT_OUT = "(left out: could not be checked for passwords)"
SPARE = 4000          # characters looked at past the limit: a key or card number at the cut is seen whole
EDGE = 512            # ...and this much of the end is not written when the text was cut before the check
MOST_ITEMS = 100      # of a list or a dict in the arguments

# "Password: swordfish": a word with no digit or symbol passes the screen rules; in a log the whole value goes.
_PASSWORD_LINE = re.compile(
    r"^(?P<head>[^\n]{0,60}?\b(?:password|passwd|passcode|pwd|passwort|kennwort|mot de passe|contraseña|contrasena|"
    r"senha|wachtwoord|hasło|haslo|parola|пароль|पासवर्ड|api[_ -]?key|client[_ ]secret|secret|access[_ ]token|token)"
    r"[\"']?\s{0,3}[:=]\s{0,3})(?P<value>[^\s•][^\n]*)$", re.I | re.M)
# An argument whose name says its value is a secret. ("max_tokens", "keys": "cmd+a" and "code" are not.)
_SECRET_NAME = re.compile(r"(?<![a-z])(?:password|passwd|passcode|pwd|secret|token|api[_ -]?key|access[_ -]?key|"
                          r"private[_ -]?key|cvv|cvc|otp|pin|authorization|cookie)(?![a-z])|passwords\b", re.I)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")                   # clientSecret, accessToken
# "My Wi-Fi password is bluehouse", and what screen_memory left of one ("•••&3"): the whole word goes.
_SAID = re.compile(r"\b((?:passwords?|passwd|passcodes?|passphrase|passwort|kennwort|contraseña|mot de passe|senha|пароль|पासवर्ड)\s{0,2}"
                   r"(?:(?:is|are|was|ist|es|est|é)(?:\s{0,2}:\s{0,3}|\s{1,3})|[:=]\s{1,3}))"
                   r"(?!(?:not|wrong|incorrect|required|needed|too|the|a|an|on|in|for|right|correct|missing|empty|invalid|expired|saved|"
                   r"stored|kept|managed|always|never|only|also|your|my|this|that|there|used|set|changed|asked|hidden|shown)(?:[\s.,;:!?)]|$))[\"']?[^\s\"',;]{3,}", re.I)
_HALF = re.compile(r"(?<![?&\w])•••(?=[^\s•\"',;)\]}])[^\s\"',;)\]}]+")
_FLAGS = re.compile(r"\b(sshpass\s+(?:-\S+\s+)*?-p\s*|(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n|;&]*?\s-p(?=\S)|"
                    r"curl\b[^\n|;&]*?\s(?:-u|--user)[\s=]+[\"']?[^\s:\"']+:|\s--password[\s=]+)(?:\"[^\"]*\"|'[^']*'|\S+)", re.I)
# A field named so in the arguments: what is typed into it is kept as its length only.
_SECRET_FIELD = re.compile(r"password|passcode|passwd|passphrase|\bpin\b|\bcvv\b|\bcvc\b|\botp\b|one.?time|"
                           r"\bsecret\b|\btoken\b|\bkey\b(?!board)|\bcode\b", re.I)
_PLAIN_CODE = re.compile(r"\b(?:vs|visual studio|source|zip|postal|post|country|area|qr|bar|promo|discount) ?code\b|"
                         r"\bcode (?:editor|block|search|review)\b|\bkey (?:points|takeaways|results)\b", re.I)
_FIELD_NAMES = ("target", "field", "label", "into", "name", "element", "selector")
_TYPED = ("text", "value")


def text(value, limit: int = 4000, secrets=()) -> str:
    """`value` as it may be written to a log, at most `limit` characters."""
    try:
        from mint.knowledge import screen_memory
        raw = str(value)
        cut = len(raw) > limit + SPARE
        if cut:
            raw = raw[:limit + SPARE]
        for secret in secrets:
            raw = raw.replace(secret, MASK)
        plain = raw
        for _ in range(2):                       # JSON inside JSON: \\n, \" hide the line and the label
            if "\\" not in plain:
                break
            plain = plain.replace('\\\\', '\\').replace('\\"', '"').replace("\\n", "\n").replace("\\r", "\n") \
                .replace("\\t", "\t")
        plain = "\n".join(plain.splitlines())
        masked = _FLAGS.sub(lambda m: m[1] + MASK, _SAID.sub(lambda m: m[1] + MASK, plain))
        masked = _PASSWORD_LINE.sub(lambda m: m.group("head") + MASK, screen_memory.scrubbed(masked)[0])
        masked = _HALF.sub(MASK, masked)
        out = raw if masked == plain else masked             # nothing secret: written as it was
        return out[:max(0, min(limit, len(out) - EDGE))] if cut else out[:limit]
    except Exception:
        return LEFT_OUT


def _secret_field(item: dict) -> bool:
    named = " ".join(str(item.get(k) or "")[:200] for k in _FIELD_NAMES)
    return bool(_SECRET_FIELD.search(_PLAIN_CODE.sub(" ", named)))


def _hidden(value, secrets: list) -> str:
    said = str(value)
    if len(said) >= 3:
        secrets.append(said)                     # the result may say it back
    return f"({len(said)} characters, not kept)"


def _clean(value, limit: int, secrets: list, depth: int = 0):
    if isinstance(value, str):
        return text(value, limit)
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        typing_secret = _secret_field(value)
        out = {}
        for key, item in list(value.items())[:MOST_ITEMS]:
            name = str(key)
            if isinstance(item, (str, int, float)) and not isinstance(item, bool) and item != "" and (
                    _SECRET_NAME.search(_CAMEL.sub(" ", name).replace("_", " ")) or (typing_secret and name in _TYPED)):
                out[name] = _hidden(item, secrets)
            else:
                out[name] = _clean(item, limit, secrets, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        out, after_secret = [], False
        for item in list(value)[:MOST_ITEMS]:    # steps: click the "Password" field, then type
            if isinstance(item, dict) and after_secret and str(item.get("action")) == "type" and item.get("text"):
                item = dict(item, text=_hidden(item["text"], secrets))
            if isinstance(item, dict) and str(item.get("action")) != "type":
                after_secret = _secret_field(item)
            out.append(_clean(item, limit, secrets, depth + 1))
        return out
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return text(value, limit)


def call(args, limit: int = 600) -> tuple[str, list[str]]:
    """A tool call's arguments -> (as JSON for a log, the values hidden by name: give them to text() for the
    result)."""
    secrets: list[str] = []
    try:
        shown = json.dumps(_clean(args, limit, secrets), ensure_ascii=False, default=str)[:limit]
    except Exception:
        shown = LEFT_OUT
    return shown, secrets
