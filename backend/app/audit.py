from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from .db import AuditLog, User
from .redact import mask_secrets
from .security import client_ip

SECRET_HINTS = ("key", "token", "password", "secret")


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: ("***" if any(h in k.lower() for h in SECRET_HINTS) else _scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return mask_secrets(obj)


def audit(db: Session, request: Request | None, user: User | None, action: str,
          target: str = "", details: dict | None = None) -> None:
    db.add(AuditLog(username=user.username if user else "", action=action, target=target,
                    details=_scrub(details or {}), ip=client_ip(request) if request else ""))
    db.commit()
