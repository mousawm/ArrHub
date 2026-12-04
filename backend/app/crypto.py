"""Credential encryption at rest (Fernet, key derived from ARRHUB_SECRET_KEY)."""
from __future__ import annotations

import base64
import json
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import get_settings


@lru_cache
def _fernet() -> Fernet:
    secret = get_settings().resolved_secret_key().encode()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"arrhub-credentials-v1", info=b"fernet").derive(secret)
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_json(data: dict) -> str:
    if not data:
        return ""
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_json(token: str) -> dict:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken as exc:  # wrong ARRHUB_SECRET_KEY
        raise RuntimeError("Cannot decrypt stored credentials: ARRHUB_SECRET_KEY changed?") from exc
