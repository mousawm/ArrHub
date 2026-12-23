"""Media Timeline, global search and the merged activity feed."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors.base import ref
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services import crossapp, removal

router = APIRouter(prefix="/api", tags=["cross-app"], dependencies=[Depends(get_current_user)])


def _rows(db: Session) -> list[Integration]:
    return db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()


@router.get("/search")
async def search(q: str = Query(min_length=2, max_length=100), db: Session = Depends(get_db)):
    return await crossapp.search(_rows(db), q.strip())


@router.get("/activity")
async def activity(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    return await crossapp.activity(_rows(db), limit)


@router.get("/journeys")
async def journeys(db: Session = Depends(get_db)):
    return await crossapp.journeys(_rows(db))


@router.get("/journeys/library")
async def journey_library(type: Literal["movie", "series"], db: Session = Depends(get_db)):
    return await crossapp.library(_rows(db), type)


@router.get("/journeys/coverage")
async def journey_coverage(type: Literal["movie", "series"], app: int = Query(ge=1), item: int = Query(ge=1), db: Session = Depends(get_db)):
    from ..connectors.base import ConnectorError
    try:
        return await crossapp.coverage(_rows(db), type, app, item)
    except ConnectorError as e:
        raise HTTPException(400 if e.kind == "config" else 502, {"message": e.message, "kind": e.kind}) from e


@router.get("/timeline")
async def timeline(type: Literal["movie", "series"], tmdb: int | None = Query(None, ge=1), tvdb: int | None = Query(None, ge=1),
                   imdb: str | None = Query(None, pattern=r"^tt\d{5,10}$"), title: str | None = Query(None, max_length=200),
                   year: int | None = Query(None, ge=1870, le=2200), db: Session = Depends(get_db)):
    r = ref(type, title, tmdb, tvdb, imdb, year)
    if not r:
        raise HTTPException(422, "Give at least one of tmdb, tvdb, imdb or title")
    return await crossapp.timeline(_rows(db), r)


# ---- delete a title everywhere ------------------------------------------------------------
class TitleIn(BaseModel):
    type: Literal["movie", "series"]
    tmdb: int | None = Field(None, ge=1)
    tvdb: int | None = Field(None, ge=1)
    imdb: str | None = Field(None, pattern=r"^tt\d{5,10}$")
    title: str | None = Field(None, max_length=200)
    year: int | None = Field(None, ge=1870, le=2200)

    def ref(self) -> dict:
        if not (self.tmdb or self.tvdb or self.imdb):  # a name alone could be another title's
            raise HTTPException(422, "ArrHub only deletes a title it knows by its TMDB, TVDB or IMDb id")
        return ref(self.type, self.title, self.tmdb, self.tvdb, self.imdb, self.year)


class RemoveIn(TitleIn):
    key: str = Field(pattern=r"^[0-9a-f]{16}$")  # of the plan that was agreed to
    exclude: bool = False


@router.post("/titles/removal")
async def title_removal(body: TitleIn, db: Session = Depends(get_db)):
    """What deleting a title everywhere would delete. Changes nothing."""
    return await removal.plan(_rows(db), body.ref())


@router.post("/titles/remove")
async def title_remove(body: RemoveIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        out = await removal.run(_rows(db), body.ref(), body.key, body.exclude)
    except removal.Blocked as e:
        raise HTTPException(409, str(e)) from e
    except removal.Changed as e:
        raise HTTPException(409, "Something changed since you opened this, so nothing was deleted. Check the list again.") from e
    finally:
        crossapp.clear_activity_cache()
    say = lambda i: f"{i['app']['name']}: {i['title']}" + (f" ({i['detail']})" if i["detail"] else "")  # noqa: E731
    audit(db, request, user, "title.delete" if out["ok"] else "title.delete_partly", f"{out['title'] or 'Title'}" + (f" ({out['year']})" if out["year"] else ""),
          {"deleted": [say(i) for i in out["results"] if i["ok"]], "failed": [f"{say(i)}: {i['error']}" for i in out["results"] if not i["ok"]],
           "kept": [f"{say(i)}: {i['keep']}" for i in out["kept"]], "excluded_from_lists": body.exclude})
    return out
