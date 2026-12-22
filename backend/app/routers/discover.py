"""Discover: browse, search, request, and the settings behind it (D42)."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors.arr_automation import AVAILABILITY, MONITOR
from ..connectors.base import ConnectorError
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services import catalog, sources

router = APIRouter(prefix="/api/discover", tags=["discover"], dependencies=[Depends(get_current_user)])


def enabled_rows(db: Session) -> list[Integration]:
    return db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()


def _fail(e: Exception) -> HTTPException:
    if isinstance(e, ConnectorError):
        return HTTPException(502, {"message": e.message, "kind": e.kind})
    if isinstance(e, TimeoutError):
        return HTTPException(504, "That took too long. Try again.")
    return HTTPException(400, str(e))


READ_ERRORS = (sources.SourceError, ConnectorError, TimeoutError)


@router.get("/state")
def state(db: Session = Depends(get_db)):
    rows = enabled_rows(db)
    keys = sources.keys()
    return {"provider": catalog.provider(rows), "charts": catalog.charts(rows), "targets": catalog.targets(rows),
            "keys": {k: bool(keys.get(k)) for k in sources.KEY_NAMES}, "settings": catalog.settings(),
            "genres": {"movie": [{"id": g, "name": sources.GENRES[g]} for g in sources.MOVIE_GENRES],
                       "series": [{"id": g, "name": sources.GENRES[g]} for g in sources.SHOW_GENRES]}}


@router.get("/chart/{name}")
async def chart(name: str, page: int = Query(1, ge=1, le=500), genre: int | None = Query(None, ge=1), db: Session = Depends(get_db)):
    if name not in catalog.CHART_LABELS or (genre and genre not in sources.GENRES):
        raise HTTPException(404, "Unknown list")
    rows = enabled_rows(db)
    try:
        data = await catalog.chart(rows, name, page, genre)
    except READ_ERRORS as e:
        raise _fail(e) from e
    items, errors = await catalog.annotate(data["items"], rows)
    return {**data, "id": name, "label": catalog.CHART_LABELS[name], "items": items, "errors": errors}


@router.get("/search")
async def search(q: str = Query(min_length=2, max_length=100), page: int = Query(1, ge=1, le=500), db: Session = Depends(get_db)):
    rows = enabled_rows(db)
    try:
        data = await catalog.search(rows, q.strip(), page)
    except READ_ERRORS as e:
        raise _fail(e) from e
    items, errors = await catalog.annotate(data["items"], rows)
    return {**data, "items": items, "errors": errors}


@router.get("/title")
async def title(type: Literal["movie", "series"], tmdb: int | None = Query(None, ge=1), tvdb: int | None = Query(None, ge=1), db: Session = Depends(get_db)):
    if not tmdb and not tvdb:
        raise HTTPException(422, "Give a tmdb or tvdb id")
    try:
        return await catalog.detail(enabled_rows(db), type, tmdb, tvdb)
    except READ_ERRORS as e:
        raise _fail(e) from e


@router.get("/choices")
async def choices(db: Session = Depends(get_db)):
    """Quality profiles and root folders of every Radarr/Sonarr, for the request dialog and settings."""
    return await catalog.choices(enabled_rows(db))


class RequestIn(BaseModel):
    type: Literal["movie", "series"]
    title: str = Field(min_length=1, max_length=300)
    year: int | None = Field(None, ge=1870, le=2200)
    tmdb: int | None = Field(None, ge=1)
    tvdb: int | None = Field(None, ge=1)
    seasons: list[int] | None = Field(None, max_length=200)
    app: int | None = None
    profile_id: int | None = None
    root: str | None = Field(None, max_length=1024)

    @model_validator(mode="after")
    def _ids(self) -> "RequestIn":
        if not self.tmdb and not self.tvdb:
            raise ValueError("A TMDB or TVDB id is needed")
        return self


@router.post("/request")
async def request_title(body: RequestIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = {"type": body.type, "title": body.title, "year": body.year, "tmdb": body.tmdb, "tvdb": body.tvdb}
    try:
        out = await catalog.request_title(enabled_rows(db), t, body.seasons, {"app": body.app, "profile_id": body.profile_id, "root": body.root})
    except catalog.RequestError as e:
        raise HTTPException(400, str(e)) from e
    audit(db, request, user, "discover.request", body.title, {"type": body.type, "tmdb": body.tmdb, "seasons": body.seasons, "via": out["app"]["name"]})
    return out


# ---- settings ---------------------------------------------------------------------------------
class KindIn(BaseModel):
    app: int | None = None
    profile_id: int | None = None
    root: str | None = Field(None, max_length=1024)


class MovieIn(KindIn):
    availability: Literal[AVAILABILITY] = "released"  # type: ignore[valid-type]


class SeriesIn(KindIn):
    monitor: Literal[MONITOR] = "all"  # type: ignore[valid-type]


class SettingsIn(BaseModel):
    via: Literal["auto", "seerr", "direct"] = "auto"
    movie: MovieIn = MovieIn()
    series: SeriesIn = SeriesIn()


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    before = catalog.settings()
    value: dict[str, Any] = body.model_dump()
    catalog.save_settings(value)
    audit(db, request, user, "discover.settings", "Discover", {"from": before, "to": value})
    return value


class KeyIn(BaseModel):
    value: str = Field("", max_length=600)


@router.put("/keys/{name}")
async def put_key(name: Literal["tmdb", "trakt"], body: KeyIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Save (after checking it works) or, with an empty value, remove a TMDB/Trakt key."""
    value = body.value.strip()
    if value:
        try:
            await sources.test_key(name, value)
        except sources.SourceError as e:
            raise HTTPException(400, str(e)) from e
    sources.set_key(name, value)
    audit(db, request, user, "discover.key_saved" if value else "discover.key_removed", {"tmdb": "TMDB", "trakt": "Trakt"}[name])
    return {"set": bool(value)}


@router.get("/image")
async def image(path: str = Query(max_length=300)) -> Response:
    from .home import fetch_public_image
    if catalog.TMDB_PATH.match(path):
        return await fetch_public_image("tmdb", path)
    if catalog.TVDB_PATH.match(path):
        return await fetch_public_image("tvdb", path)
    raise HTTPException(404, "Image not available")
