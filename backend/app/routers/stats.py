"""Statistics: watching, for everyone and per person, and the library."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import Integration, User, get_db
from ..security import get_current_user, require_admin
from ..services import stats

router = APIRouter(prefix="/api/stats", tags=["stats"], dependencies=[Depends(get_current_user)])

Days = Literal["7", "30", "90", "all"]
Zone = Query(None, max_length=64, pattern=r"^[A-Za-z0-9_+\-/]+$")


def _rows(db: Session) -> list[Integration]:
    return db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()


def _days(days: str) -> int | None:
    return None if days == "all" else int(days)


@router.get("/watching")
async def watching(days: Days = "30", tz: str | None = Zone, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Totals for everyone together. Who watched what is only for admins."""
    return await stats.watched(db, _rows(db), _days(days), tz, None, people=user.is_admin)


@router.get("/person", dependencies=[Depends(require_admin)])
async def person(key: str = Query(max_length=80, pattern=r"^\d+:[A-Za-z0-9\-]+$"), days: Days = "30", tz: str | None = Zone, db: Session = Depends(get_db)):
    rows = _rows(db)
    if int(key.split(":")[0]) not in {r.id for r in rows if r.type in stats.PLAYERS}:
        raise HTTPException(404, "This person's media server isn't in ArrHub any more")
    return await stats.watched(db, rows, _days(days), tz, key, people=False)


@router.get("/library")
async def library(tz: str | None = Zone, db: Session = Depends(get_db)):
    return await stats.library(db, _rows(db), tz)


@router.get("/quality")
async def quality(db: Session = Depends(get_db)):
    return await stats.quality(_rows(db))
