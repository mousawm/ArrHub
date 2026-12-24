from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import User, UserSession, get_db
from ..security import (COOKIE_NAME, client_ip, create_session, current_session_id, delete_session,
                        get_current_user, hash_password, login_limiter, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SetupBody(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)


class ChangePassword(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=256)


def _set_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict", secure=s.cookie_secure,
                    max_age=s.session_ttl_hours * 3600, path="/")


@router.get("/state")
def auth_state(request: Request, db: Session = Depends(get_db)):
    needs_setup = db.query(User).count() == 0
    user = None
    if not needs_setup:
        try:
            u = get_current_user(request, db)
            user = {"id": u.id, "username": u.username, "is_admin": u.is_admin}
        except HTTPException:
            pass
    return {"needs_setup": needs_setup, "user": user}


@router.post("/setup")
def setup(body: SetupBody, request: Request, response: Response, db: Session = Depends(get_db)):
    if db.query(User).count() > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Admin account already exists")
    user = User(username=body.username, password_hash=hash_password(body.password), is_admin=True)
    db.add(user)
    db.commit()
    _set_cookie(response, create_session(db, user, request))
    audit(db, request, user, "auth.setup", body.username)
    return {"id": user.id, "username": user.username}


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    key = f"{client_ip(request)}:{body.username.lower()}"
    login_limiter.check(key)
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not verify_password(body.password, user.password_hash):
        audit(db, request, None, "auth.login_failed", body.username)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    login_limiter.reset(key)
    _set_cookie(response, create_session(db, user, request))
    audit(db, request, user, "auth.login", user.username)
    return {"id": user.id, "username": user.username}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    delete_session(db, request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/password")
def change_password(body: ChangePassword, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    # invalidate other sessions
    cur = current_session_id(request)
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.id != cur).delete()
    db.commit()
    audit(db, request, user, "auth.password_changed", user.username)
    return {"ok": True}


@router.get("/sessions")
def list_sessions(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cur = current_session_id(request)
    rows = db.query(UserSession).filter(UserSession.user_id == user.id).order_by(UserSession.last_seen.desc()).all()
    return [{"id": r.id[:12], "current": r.id == cur, "created_at": r.created_at, "last_seen": r.last_seen,
             "ip": r.ip, "user_agent": r.user_agent} for r in rows]


@router.delete("/sessions/{sid}")
def revoke_session(sid: str, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.id.startswith(sid)).first()
    if not row:
        raise HTTPException(404, "Session not found")
    db.delete(row)
    db.commit()
    audit(db, request, user, "auth.session_revoked", sid)
    return {"ok": True}
