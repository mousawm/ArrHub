"""ArrHub's own updates: /api/system/update/*."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import User, get_db
from ..security import get_current_user
from ..services import updates

router = APIRouter(prefix="/api/system/update", tags=["updates"], dependencies=[Depends(get_current_user)])


@router.get("")
def get_status(db: Session = Depends(get_db)):
    return updates.status(db)


@router.post("/check")
async def check_now(db: Session = Depends(get_db)):
    await updates.check(db)
    from ..services.alerts import run_alerts
    await run_alerts()  # raise (or clear) the "update available" alert right away
    return updates.status(db)


class SettingsIn(BaseModel):
    auto_check: bool | None = None
    allow_apply: bool | None = None


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cur = updates.settings(db)
    changes = {k: {"from": cur[k], "to": v} for k, v in body.model_dump(exclude_none=True).items() if cur[k] != v}
    if changes:
        updates._put(db, updates.SETTINGS_KEY, {**cur, **{k: c["to"] for k, c in changes.items()}})
        audit(db, request, user, "update.settings", "ArrHub", changes)
    return updates.status(db)


@router.post("/watchtower/test")
async def test_watchtower():
    return await updates.test_watchtower()


@router.post("/apply")
async def apply(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    st = updates.status(db)
    if not st["allow_apply"]:
        raise HTTPException(403, "Updating from ArrHub is turned off. Turn it on in Settings → Updates.")
    if not st["watchtower"]["configured"]:
        raise HTTPException(409, "Watchtower isn't set up. See Settings → Updates for the steps.")
    if not (st["update_available"] or (st["dev"] and st["latest"])):
        raise HTTPException(409, "ArrHub is already on the latest release.")
    if st["pending"]:
        raise HTTPException(409, "An update is already in progress.")
    updates.begin(db, st["latest"], user.username)
    audit(db, request, user, "update.start", "ArrHub", {"from": st["current"], "to": st["latest"]})
    try:
        outcome = await updates.trigger(st["latest"])
    except updates.UpdateError as e:
        updates.clear_pending(db)
        audit(db, request, user, "update.failed", "ArrHub", {"from": st["current"], "to": st["latest"], "error": str(e)})
        raise HTTPException(502, str(e)) from e
    if outcome == "no_change":
        updates.clear_pending(db)
        raise HTTPException(409, f"Watchtower found no newer ArrHub image. The {st['latest']} image may still be building; try again in a few minutes.")
    return {"started": True, "from": st["current"], "to": st["latest"]}
