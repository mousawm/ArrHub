from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, ForeignKey, Integer, String, Text,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(256), default="")


class Integration(Base):
    __tablename__ = "integrations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(64))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    url_base: Mapped[str] = mapped_column(String(255), default="")
    use_https: Mapped[bool] = mapped_column(Boolean, default=False)
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    credentials: Mapped[str] = mapped_column(Text, default="")  # Fernet-encrypted JSON
    accent_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    poll_interval: Mapped[int] = mapped_column(Integer, default=30)
    options: Mapped[dict] = mapped_column(JSON, default=dict)  # feature toggles
    proxmox_vmid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(255), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")


class KeyValue(Base):
    """Global app settings and per-user preferences (key namespaced, e.g. 'user:1:home_layout')."""
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


_engine = None
_SessionLocal: sessionmaker[Session] | None = None


def init_db(url: str | None = None) -> None:
    global _engine, _SessionLocal
    settings = get_settings()
    if url is None:
        settings.config_dir.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{settings.db_path}"
    from sqlalchemy.pool import NullPool, StaticPool
    # A request keeps its connection while it waits for another app. With a limited pool, a page full of posters
    # can take every connection; the poller then waits for one on the event loop, which stops the requests that
    # would give one back, and the whole server hangs. Opening a SQLite file is cheap, so there is no limit to hit.
    kw = {"poolclass": StaticPool if url == "sqlite://" else NullPool}
    _engine = create_engine(url, connect_args={"check_same_thread": False}, **kw)

    @event.listens_for(_engine, "connect")
    def _pragmas(dbapi_conn, _):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(_engine)
    _SessionLocal = sessionmaker(_engine, expire_on_commit=False)


def SessionLocal() -> Session:  # noqa: N802
    assert _SessionLocal is not None, "init_db() not called"
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Alert(Base):
    """A condition detected across the stack. Rows persist so acknowledge/snooze/history work."""
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    integration_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    severity: Mapped[str] = mapped_column(String(16))  # info | warning | error
    category: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TrashRun(Base):
    """One built-in TRaSH preview or sync (D32–D35). Results use the same shape as Recyclarr's."""
    __tablename__ = "trash_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trigger: Mapped[str] = mapped_column(String(16), default="manual")  # manual | scheduled
    preview: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    service: Mapped[str | None] = mapped_column(String(16), nullable=True)
    instances: Mapped[list] = mapped_column(JSON, default=list)
    progress: Mapped[list] = mapped_column(JSON, default=list)
    results: Mapped[dict] = mapped_column(JSON, default=dict)
    guide_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skipped_because: Mapped[str | None] = mapped_column(Text, nullable=True)



class Play(Base):
    """Something a person watched (D46). `seen` rows were timed by ArrHub while it played. `server` rows come from what the media
    server remembers: they say when, and are as long as the title is."""
    __tablename__ = "plays"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    integration_id: Mapped[int] = mapped_column(Integer, index=True)
    source: Mapped[str] = mapped_column(String(8))  # seen | server
    user_id: Mapped[str] = mapped_column(String(64))
    user_name: Mapped[str] = mapped_column(String(128), default="")
    item_id: Mapped[str] = mapped_column(String(64))
    title_id: Mapped[str] = mapped_column(String(64), index=True)  # the movie, or the episode's show
    unit: Mapped[str] = mapped_column(String(400), index=True)  # the same movie or episode, whichever copy of it was played
    kind: Mapped[str] = mapped_column(String(8))  # movie | episode | other
    title: Mapped[str] = mapped_column(String(255))  # the movie or show
    episode: Mapped[str] = mapped_column(String(255), default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tmdb: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tvdb: Mapped[str | None] = mapped_column(String(32), nullable=True)
    imdb: Mapped[str | None] = mapped_column(String(32), nullable=True)
    image: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    ended: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)  # watched, pauses left out
    runtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    device: Mapped[str] = mapped_column(String(128), default="")
    client: Mapped[str] = mapped_column(String(128), default="")
    method: Mapped[str | None] = mapped_column(String(16), nullable=True)  # direct_play | direct_stream | transcode


class NotificationTarget(Base):
    """Where alerts are sent (Stage 12, D37): Apprise URLs (built-in library) or an external Apprise API.
    URLs, API addresses and keys live in `secret` (Fernet-encrypted JSON) and never reach the browser."""
    __tablename__ = "notification_targets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="apprise")  # apprise | apprise_api
    secret: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[list] = mapped_column(JSON, default=list)  # non-secret description, e.g. ["tgram://", "ntfy://"]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    min_severity: Mapped[str] = mapped_column(String(16), default="warning")  # info | warning | error
    categories: Mapped[list] = mapped_column(JSON, default=list)  # empty = all
    on_resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BrainAction(Base):
    """Something the Brain did, wants to do, or was told not to do (D41). One open row per fingerprint."""
    __tablename__ = "brain_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rule: Mapped[str] = mapped_column(String(32), index=True)
    fingerprint: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # suggested | done | failed | dismissed
    title: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(255), default="")  # what is done, in words
    reason: Mapped[str] = mapped_column(Text, default="")         # why
    automatic: Mapped[bool] = mapped_column(Boolean, default=False)
    integration_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)        # size, details[], image, media ref
    error: Mapped[str] = mapped_column(Text, default="")


class BrainMemory(Base):
    """What the Brain has to remember between runs: how long something has been stuck, when it last searched, …"""
    __tablename__ = "brain_memory"
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    first: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class ListItem(Base):
    """A title a synced list has already dealt with, so removing it from Radarr/Sonarr later never re-adds it (D43)."""
    __tablename__ = "list_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    list_id: Mapped[str] = mapped_column(String(16), index=True)
    key: Mapped[str] = mapped_column(String(64), index=True)  # movie:<tmdb> | series:<tmdb>
    title: Mapped[str] = mapped_column(String(255), default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16))  # requested | exists | failed
    detail: Mapped[str] = mapped_column(Text, default="")
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
