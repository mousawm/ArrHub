"""Keep credentials out of text that other apps wrote.

Error, health and log messages often quote the URL that failed, with the API key still in it:
"HTTP request failed: [429:TooManyRequests] [GET] at [http://host/1/api?t=caps&apikey=…]". `mask_secrets` replaces only the
secret value, so the host, path and status stay readable.

Only for text that is shown or logged. Never use it on settings that are sent back to an app: the mask would be saved.
"""
from __future__ import annotations

import logging
import re
from typing import Any

MASK = "***"

# Names that always hold a secret. Prefixes come for free: x-plex-token, access_token, X-Api-Key, client_secret.
_NAME = r"(?:(?:api|pass|auth|rss|access|secret|private|session)[-_]?key|token|password|passwd|passphrase|secret|(?<![a-z])(?:torrent_)?(?:pass|pwd))"
_LONG = r"(?=[a-z._~+/-]*\d)[\w.~+/=-]{16,}"  # looks like a key, not like a word of a sentence

# https://user:password@host
_USERINFO = re.compile(r"(://)([^\s/?#\"<>@:]*)(:?)[^\s/?#\"<>]*@")
# apikey=value, also percent-encoded inside another URL. The value may be quoted.
_PARAM = re.compile(rf"({_NAME}(?:=|%3D))(\"[^\"]*\"|'[^']*'|[^\s&\"'<>]+)", re.I)
# Names that are too common to trust outside a query string.
_QUERY = re.compile(r"((?:[?&;]|\\u0026|%26)(?:key|auth|sig|signature|sid)(?:=|%3D))([^\s&\"'<>]+)", re.I)
_NEWZNAB = re.compile(r"((?:[?&;]|\\u0026|%26)r(?:=|%3D))([a-z0-9]{20,})", re.I)  # indexers' download links: &i=<user>&r=<key>
# "apiKey": "value" in a quoted JSON body
_JSON = re.compile(rf"({_NAME}\\?[\"']\s*:\s*\\?[\"'])([^\"'\s\\]+)", re.I)
# X-Api-Key: value. "ApiKey: Unable to connect" is a normal validation message, so the value has to look like a key.
_HEADER = re.compile(rf"({_NAME}\s*:\s*|\b(?:bearer|basic)\s+)({_LONG})", re.I)
# Secrets that are part of the path: tracker passkeys, Telegram bots, Discord and Slack webhooks
_PATH = re.compile(r"(/announce(?:\.php)?/|/bot\d+(?::|%3A)|/webhooks/\d+/|hooks\.slack\.com/services/)([\w/-]{16,})", re.I)
_ANNOUNCE = re.compile(r"(/)([a-z0-9]{16,})(?=/announce)", re.I)


def _hide(m: re.Match[str]) -> str:
    value = m.group(2)
    # what closes the sentence or bracket around the URL isn't part of the value
    return m.group(1) + MASK + value[len(value.rstrip(")]}.,;:")):]


def mask_secrets(text: Any) -> Any:
    """The same text with the values of credentials replaced by ***. Anything that isn't text is returned as it is."""
    if not isinstance(text, str) or not text:
        return text
    text = _USERINFO.sub(lambda m: f"{m[1]}{m[2]}:{MASK}@" if m[3] else f"{m[1]}{MASK}@", text)
    for rx in (_PARAM, _QUERY, _NEWZNAB, _JSON, _HEADER, _PATH, _ANNOUNCE):
        text = rx.sub(_hide, text)
    return text


class MaskingFormatter(logging.Formatter):
    """Masks the finished log line, so tracebacks are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        return mask_secrets(super().format(record))
