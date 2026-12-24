"""Encrypted settings export/import (Stage 12, D38): /api/backup/*."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import Integration, User, get_db
from ..security import get_current_user, verify_password
from ..services import backup
from ..services.poller import poller

router = APIRouter(prefix="/api/backup", tags=["backup"], dependencies=[Depends(get_current_user)])


def _password(db: Session, request: Request, user: User, password: str, action: str) -> None:
    if not verify_password(password, user.password_hash):
        audit(db, request, user, f"{action}_denied", "wrong account password")
        raise HTTPException(403, "Wrong account password")


class ExportIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    passphrase: str = Field(min_length=1, max_length=256)


@router.post("/export")
def export(body: ExportIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _password(db, request, user, body.password, "backup.export")
    payload = backup.collect(db, user.id)
    try:
        data = backup.encrypt(payload, body.passphrase)
    except backup.BackupError as e:
        raise HTTPException(422, str(e)) from e
    audit(db, request, user, "backup.export", "settings", {"integrations": len(payload["integrations"]),
                                                            "notification_targets": len(payload["notification_targets"])})
    name = f"arrhub-settings-{datetime.now(timezone.utc):%Y%m%d-%H%M}.arrhub"
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                                          "Cache-Control": "no-store"})


async def _read(file: UploadFile, passphrase: str) -> tuple[dict, dict]:
    raw = await file.read(backup.MAX_FILE + 1)
    try:
        return backup.decrypt(raw, passphrase)
    except backup.BackupError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), passphrase: str = Form(..., max_length=256),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    header, payload = await _read(file, passphrase)
    return {"created": header.get("created"), "counts": header.get("counts"), "plan": backup.plan(db, user.id, payload)}


@router.post("/import/apply")
async def import_apply(request: Request, file: UploadFile = File(...), passphrase: str = Form(..., max_length=256),
                       password: str = Form(..., max_length=256), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _password(db, request, user, password, "backup.import")
    header, payload = await _read(file, passphrase)
    p = backup.plan(db, user.id, payload)
    try:
        removed = backup.apply(db, user.id, payload)
    except backup.BackupError as e:
        raise HTTPException(422, str(e)) from e
    from ..services.watching import watching
    for iid in removed:
        poller.forget(iid)
        watching.forget(iid)
    for r in db.query(Integration).all():
        poller.invalidate(r.id)
    ig = p["integrations"]
    audit(db, request, user, "backup.import", "settings", {
        "file_created": header.get("created"), "added": [i["name"] for i in ig["added"]], "removed": [i["name"] for i in ig["removed"]],
        "changed": [i["name"] for i in ig["changed"]], "settings_changed": len(p["settings"]), "total": p["total"]})
    return {"ok": True, "total": p["total"], "removed": len(ig["removed"])}
