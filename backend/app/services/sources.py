"""TMDB and Trakt: where Discover and list sync read titles from (D42, D43).

Both need the owner's own free key. Keys are encrypted at rest and never returned to the browser.
Every title is normalized to the same shape, so the rest of ArrHub doesn't care where it came from.
"""
from __future__ import annotations

import re
import time
from typing import Any

import httpx

from ..config import get_settings
from ..crypto import decrypt_json, encrypt_json
from ..db import SessionLocal
from .kv import kv_get, kv_put

KEYS_KEY = "catalog:keys"
KEY_NAMES = ("tmdb", "trakt")
CACHE_MAX = 600
_cache: dict[str, tuple[float, Any]] = {}

# TMDB's genre ids (movies and shows share one list here; the ids don't clash).
GENRES = {28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy",
          36: "History", 27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance", 878: "Science Fiction", 10770: "TV Movie", 53: "Thriller",
          10752: "War", 37: "Western", 10759: "Action & Adventure", 10762: "Kids", 10763: "News", 10764: "Reality", 10765: "Sci-Fi & Fantasy",
          10766: "Soap", 10767: "Talk", 10768: "War & Politics"}
MOVIE_GENRES = (28, 12, 16, 35, 80, 99, 18, 10751, 14, 36, 27, 10402, 9648, 10749, 878, 53, 10752, 37)
SHOW_GENRES = (10759, 16, 35, 80, 99, 18, 10751, 10762, 9648, 10764, 10765, 10768, 37)


class SourceError(Exception):
    """A readable reason TMDB or Trakt couldn't be used. Never contains a key or a URL with one."""


# ---- keys ------------------------------------------------------------------------------------
def keys() -> dict[str, str]:
    with SessionLocal() as db:
        try:
            return decrypt_json(kv_get(db, KEYS_KEY).get("enc") or "")
        except RuntimeError:
            return {}


def set_key(name: str, value: str) -> None:
    cur = keys()
    if value:
        cur[name] = value
    else:
        cur.pop(name, None)
    with SessionLocal() as db:
        kv_put(db, KEYS_KEY, {"enc": encrypt_json(cur)})
    _cache.clear()


def clear_cache() -> None:
    _cache.clear()


async def _cached(key: str, ttl: float, load) -> Any:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = await load()
    if len(_cache) > CACHE_MAX:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[: CACHE_MAX // 4]:
            _cache.pop(k, None)
    _cache[key] = (time.monotonic(), value)
    return value


async def _get(name: str, url: str, headers: dict[str, str], params: dict[str, Any]) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12, connect=6), follow_redirects=True) as c:
            r = await c.get(url, headers={"Accept": "application/json", "User-Agent": "ArrHub", **headers}, params=params)
    except httpx.TimeoutException as e:
        raise SourceError(f"{name} didn't answer in time") from e
    except httpx.HTTPError as e:
        raise SourceError(f"Couldn't reach {name} ({e.__class__.__name__}). ArrHub's container needs internet access for this.") from e
    if r.status_code in (401, 403):
        raise SourceError(f"{name} refused the key, or this list is private")
    if r.status_code == 404:
        raise SourceError(f"{name} doesn't know that list or title")
    if r.status_code == 429:
        raise SourceError(f"{name} asked ArrHub to slow down. Try again in a minute.")
    if r.status_code >= 400:
        raise SourceError(f"{name} answered with an error ({r.status_code})")
    return r


def _json(name: str, r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError as e:
        raise SourceError(f"{name} sent something ArrHub can't read") from e


# ---- normalized titles -------------------------------------------------------------------------
def image(path: str | None, size: str = "w342") -> str | None:
    """A TMDB image path as an ArrHub address (fetched server-side; the browser never contacts TMDB)."""
    return f"/api/discover/image?path=/t/p/{size}{path}" if path and re.fullmatch(r"/[A-Za-z0-9_\-]+\.(jpg|png)", path) else None


def _year(date: Any) -> int | None:
    s = str(date or "")[:4]
    return int(s) if s.isdigit() else None


def title(type_: str, name: str | None, *, tmdb: int | None = None, tvdb: int | None = None, imdb: str | None = None, date: str | None = None,
          year: int | None = None, overview: str | None = None, rating: float | None = None, poster: str | None = None, backdrop: str | None = None,
          genres: list[str] | None = None) -> dict[str, Any]:
    return {"type": type_, "title": name or "Untitled", "tmdb": tmdb, "tvdb": tvdb, "imdb": imdb, "date": date or None, "year": year or _year(date),
            "overview": (overview or "")[:700], "rating": round(rating, 1) if rating else None, "poster": poster, "backdrop": backdrop, "genres": genres or []}


def from_tmdb(r: dict[str, Any], kind: str | None = None) -> dict[str, Any] | None:
    """A TMDB (snake_case) or Seerr (camelCase) search/discover result."""
    k = r.get("media_type") or r.get("mediaType") or kind
    if k not in ("movie", "tv", "series") or not r.get("id"):
        return None
    movie = k == "movie"
    g = r.get("genre_ids") or r.get("genreIds") or [x.get("id") for x in r.get("genres") or [] if isinstance(x, dict)]
    ext = r.get("external_ids") or r.get("externalIds") or {}
    return title("movie" if movie else "series", r.get("title") or r.get("name"), tmdb=r["id"],
                 tvdb=ext.get("tvdb_id") or ext.get("tvdbId"), imdb=ext.get("imdb_id") or ext.get("imdbId") or r.get("imdb_id") or r.get("imdbId"),
                 date=(r.get("release_date") or r.get("releaseDate")) if movie else (r.get("first_air_date") or r.get("firstAirDate")),
                 overview=r.get("overview"), rating=r.get("vote_average") or r.get("voteAverage"),
                 poster=image(r.get("poster_path") or r.get("posterPath")), backdrop=image(r.get("backdrop_path") or r.get("backdropPath"), "w780"),
                 genres=[GENRES[i] for i in g if i in GENRES])


def details(r: dict[str, Any], kind: str) -> dict[str, Any]:
    """A full title page from TMDB or Seerr details (same content, different casing)."""
    out = from_tmdb({**r, "media_type": "movie" if kind == "movie" else "tv"}) or {}
    credits_ = r.get("credits") or {}
    run = r.get("runtime") or next(iter(r.get("episode_run_time") or r.get("episodeRunTime") or []), None)
    out |= {
        "tagline": r.get("tagline") or None, "runtime": run or None, "release_status": r.get("status"),
        "cast": [{"name": c.get("name"), "character": c.get("character"), "image": image(c.get("profile_path") or c.get("profilePath"), "w185")}
                 for c in (credits_.get("cast") or [])[:10]],
        "seasons": [{"season": s.get("season_number", s.get("seasonNumber")), "episodes": s.get("episode_count", s.get("episodeCount")), "name": s.get("name"),
                     "date": s.get("air_date") or s.get("airDate")} for s in r.get("seasons") or [] if (s.get("season_number", s.get("seasonNumber")) or 0) > 0],
        "networks": [n.get("name") for n in (r.get("networks") or r.get("production_companies") or r.get("productionCompanies") or [])[:2] if n.get("name")],
    }
    vids = (r.get("videos") or {}).get("results") or r.get("relatedVideos") or []
    yt = next((v for v in vids if v.get("site") == "YouTube" and v.get("type") == "Trailer" and re.fullmatch(r"[\w-]{6,20}", v.get("key") or "")), None)
    out["trailer"] = f"https://www.youtube.com/watch?v={yt['key']}" if yt else None
    return out


# ---- TMDB ----------------------------------------------------------------------------------------
TMDB_CHARTS = {"trending": "/trending/all/week", "movies_popular": "/movie/popular", "shows_popular": "/tv/popular", "movies_upcoming": "/movie/upcoming",
               "shows_upcoming": "/tv/on_the_air", "movies_top": "/movie/top_rated", "shows_top": "/tv/top_rated"}


async def tmdb(path: str, ttl: float = 1800, key: str | None = None, **params: Any) -> Any:
    key = key or keys().get("tmdb")
    if not key:
        raise SourceError("Add a TMDB key first")
    # Both kinds of key work: the short v3 API key (a query parameter) and the long read access token (a bearer).
    token = len(key) > 40
    headers = {"Authorization": f"Bearer {key}"} if token else {}

    async def load() -> Any:
        r = await _get("TMDB", get_settings().tmdb_api.rstrip("/") + path, headers, {**params, **({} if token else {"api_key": key})})
        return _json("TMDB", r)
    return await _cached(f"tmdb:{path}:{sorted(params.items())}", ttl, load) if ttl else await load()


async def tmdb_chart(chart: str, page: int = 1, genre: int | None = None) -> dict[str, Any]:
    if chart not in TMDB_CHARTS:
        raise SourceError("Unknown list")
    kind = None if chart == "trending" else "movie" if chart.startswith("movies") else "tv"
    if genre and kind:
        sort = "vote_average.desc" if chart.endswith("_top") else "popularity.desc"
        extra = {"vote_count.gte": 300} if chart.endswith("_top") else {}
        data = await tmdb(f"/discover/{kind}", with_genres=int(genre), sort_by=sort, page=page, **extra)
    else:
        data = await tmdb(TMDB_CHARTS[chart], page=page)
    return {"items": [t for t in (from_tmdb(r, kind) for r in data.get("results") or []) if t], "page": page, "pages": min(data.get("total_pages") or 1, 500)}


async def tmdb_list(list_id: str, limit: int = 500) -> tuple[str, list[dict[str, Any]]]:
    out: list[dict[str, Any]] = []
    name, page = "", 1
    while len(out) < limit:
        data = await tmdb(f"/list/{int(list_id)}", ttl=300, page=page)
        name = name or data.get("name") or ""
        rows = data.get("items") or []
        out += [t for t in (from_tmdb(r, "movie") for r in rows) if t]
        if not rows or page >= (data.get("total_pages") or 1):
            break
        page += 1
    return name, out[:limit]


# ---- Trakt -----------------------------------------------------------------------------------------
TRAKT_CHARTS = {f"{k}_{c}": f"/{'movies' if k == 'movies' else 'shows'}/{path}" for k in ("movies", "shows")
                for c, path in (("trending", "trending"), ("popular", "popular"), ("anticipated", "anticipated"), ("watched", "watched/weekly"))}


def _trakt_title(row: dict[str, Any], hint: str | None) -> dict[str, Any] | None:
    # Lists wrap the title ({type, movie:{…}}); some charts return it bare.
    kind = "movie" if row.get("movie") else "series" if row.get("show") else hint
    x = row.get("movie") or row.get("show") or (row if row.get("ids") else None)
    if not kind or not x:
        return None
    ids = x.get("ids") or {}
    return title(kind, x.get("title"), tmdb=ids.get("tmdb"), tvdb=ids.get("tvdb"), imdb=ids.get("imdb"), year=x.get("year"),
                 date=x.get("released") or (x.get("first_aired") or "")[:10], overview=x.get("overview"), rating=x.get("rating"),
                 genres=[str(g).replace("-", " ").title() for g in x.get("genres") or []])


async def trakt(path: str, limit: int, hint: str | None = None, key: str | None = None) -> list[dict[str, Any]]:
    """Titles from a Trakt endpoint. Trakt caps a page at 250 and wants page and limit spelled out."""
    key = key or keys().get("trakt")
    if not key:
        raise SourceError("Add a Trakt client ID first")

    async def load() -> list[dict[str, Any]]:
        rows: list[dict] = []
        page, size = 1, min(250, limit)
        while len(rows) < limit:
            r = await _get("Trakt", get_settings().trakt_api.rstrip("/") + path, {"trakt-api-version": "2", "trakt-api-key": key},
                           {"page": page, "limit": size, "extended": "full"})
            got = _json("Trakt", r)
            rows += got if isinstance(got, list) else []
            pages = int(r.headers.get("X-Pagination-Page-Count") or 1)
            if not got or page >= pages:
                break
            page += 1
        return [t for t in (_trakt_title(x, hint) for x in rows[:limit]) if t]
    return await _cached(f"trakt:{path}:{limit}", 300, load)


async def test_key(name: str, value: str) -> None:
    if name == "tmdb":
        await tmdb("/configuration", ttl=0, key=value)
    else:
        await _get("Trakt", get_settings().trakt_api.rstrip("/") + "/movies/trending", {"trakt-api-version": "2", "trakt-api-key": value}, {"page": 1, "limit": 1})
