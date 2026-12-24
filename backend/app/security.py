from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .config import get_settings
from .db import User, UserSession, get_db, utcnow

COOKIE_NAME = "arrhub_session"


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def create_session(db: Session, user: User, request: Request) -> str:
    token = secrets.token_urlsafe(32)
    ttl = timedelta(hours=get_settings().session_ttl_hours)
    db.add(UserSession(
        id=_hash_token(token), user_id=user.id, expires_at=utcnow() + ttl,
        ip=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:256],
    ))
    db.commit()
    return token


def delete_session(db: Session, token: str | None) -> None:
    if token:
        db.query(UserSession).filter(UserSession.id == _hash_token(token)).delete()
        db.commit()


def current_session_id(request: Request) -> str | None:
    token = request.cookies.get(COOKIE_NAME)
    return _hash_token(token) if token else None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    sess = db.get(UserSession, _hash_token(token))
    now = utcnow()
    if not sess or _aware(sess.expires_at) < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    if (now - _aware(sess.last_seen)).total_seconds() > 60:
        sess.last_seen = now
        db.commit()
    user = db.get(User, sess.user_id)
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can see this")
    return user


def _aware(dt):  # SQLite drops tzinfo
    from datetime import timezone
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class RateLimiter:
    """Simple in-memory sliding window limiter (single-process app)."""

    def __init__(self, max_attempts: int, window_s: int) -> None:
        self.max, self.window = max_attempts, window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.max:
            retry = int(self.window - (now - q[0])) + 1
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"Too many login attempts. Try again in {retry}s.",
                                headers={"Retry-After": str(retry)})
        q.append(now)

    def reset(self, key: str) -> None:
        self.hits.pop(key, None)


login_limiter = RateLimiter(max_attempts=5, window_s=60)
