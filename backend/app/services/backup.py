"""Settings export/import (Stage 12, D38): everything, encrypted with a passphrase.

The file holds every integration (with its credentials), ArrHub's settings and preferences,
TRaSH choices, alert rules and notification targets. It does not hold user accounts,
sessions, the audit log, alert history or run history.

Encryption: scrypt (N=2^15, r=8, p=1) derives a 256-bit key from the passphrase; AES-256-GCM
encrypts the JSON payload, with the file header as associated data so it can't be altered.
Import is a restore: it replaces the configuration, keeping integration ids so every
reference (TRaSH choices, Home layout, ArrHub's own LXC) stays valid.
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy.orm import Session

from ..crypto import decrypt_json, encrypt_json
from ..db import Integration, KeyValue, ListItem, NotificationTarget

FORMAT = "arrhub-export"
VERSION = 1
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
MIN_PASSPHRASE = 12
MAX_FILE = 5 * 1024 * 1024
# kv keys never exported (runtime state, logs)
SKIP_KV_PREFIX = ("notify:log", "update:status", "update:pending", "update:last", "brain:state", "lists:state", "stats:")
# not plain settings: secrets are decrypted for the (encrypted) export, and the lists' memory lives in its own table
CATALOG_KEYS, LIST_MEMORY = "catalog:keys", "lists:handled"
LIST_FIELDS = ("list_id", "key", "title", "year", "state")
INTEGRATION_FIELDS = ("type", "name", "host", "port", "url_base", "use_https", "verify_tls", "accent_color", "enabled",
                      "sort_order", "poll_interval", "options", "proxmox_vmid")
TARGET_FIELDS = ("name", "kind", "summary", "enabled", "min_severity", "categories", "on_resolved")
KV_LABELS = {
    "trash:engine": "TRaSH engine", "trash:schedule": "TRaSH daily sync", "alerts:rules": "Alert rules",
    "notify:settings": "Notification settings", "system:arrhub_guest": "ArrHub's own container",
    "discover:settings": "Request settings", CATALOG_KEYS: "TMDB and Trakt keys", "lists:items": "Synced lists", LIST_MEMORY: "Titles synced lists already handled",
    "brain:settings": "Brain rules",
}


class BackupError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _key(passphrase: str, salt: bytes, kdf: dict) -> bytes:
    return Scrypt(salt=salt, length=32, n=kdf["n"], r=kdf["r"], p=kdf["p"]).derive(passphrase.encode())


def collect(db: Session, user_id: int) -> dict[str, Any]:
    integrations = []
    for r in db.query(Integration).order_by(Integration.id).all():
        integrations.append({"id": r.id, **{k: getattr(r, k) for k in INTEGRATION_FIELDS}, "credentials": decrypt_json(r.credentials)})
    kv: dict[str, Any] = {}
    prefs: dict[str, Any] = {}
    for row in db.query(KeyValue).all():
        if row.key.startswith(SKIP_KV_PREFIX):
            continue
        if row.key.startswith("user:"):
            parts = row.key.split(":", 2)
            if len(parts) == 3 and parts[1] == str(user_id):
                prefs[parts[2]] = row.value
            continue
        kv[row.key] = decrypt_json(row.value.get("enc") or "") if row.key == CATALOG_KEYS else row.value
    handled = [{k: getattr(x, k) for k in LIST_FIELDS} for x in db.query(ListItem).order_by(ListItem.id).all()]
    if handled:
        kv[LIST_MEMORY] = handled
    targets = [{**{k: getattr(t, k) for k in TARGET_FIELDS}, "secret": decrypt_json(t.secret)}
               for t in db.query(NotificationTarget).order_by(NotificationTarget.id).all()]
    return {"integrations": integrations, "settings": kv, "preferences": prefs, "notification_targets": targets}


def encrypt(payload: dict, passphrase: str) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {"format": FORMAT, "version": VERSION, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "kdf": {"name": "scrypt", **SCRYPT, "salt": _b64(salt)}, "cipher": "AES-256-GCM", "nonce": _b64(nonce),
              "counts": {"integrations": len(payload["integrations"]), "notification_targets": len(payload["notification_targets"])}}
    aad = json.dumps(header, sort_keys=True).encode()
    ct = AESGCM(_key(passphrase, salt, SCRYPT)).encrypt(nonce, json.dumps(payload).encode(), aad)
    return json.dumps({**header, "data": _b64(ct)}, indent=1).encode()


def decrypt(raw: bytes, passphrase: str) -> tuple[dict, dict]:
    if len(raw) > MAX_FILE:
        raise BackupError("That file is too large to be an ArrHub export")
    try:
        doc = json.loads(raw)
    except ValueError as e:
        raise BackupError("That isn't an ArrHub export file") from e
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise BackupError("That isn't an ArrHub export file")
    if doc.get("version") != VERSION:
        raise BackupError(f"Export format version {doc.get('version')} isn't supported by this ArrHub")
    data = doc.pop("data", "")
    try:
        kdf = doc["kdf"]
        if kdf.get("name") != "scrypt" or kdf.get("n", 0) > 2**20:
            raise BackupError("Unsupported key derivation")
        key = _key(passphrase, base64.b64decode(kdf["salt"]), kdf)
        aad = json.dumps(doc, sort_keys=True).encode()
        payload = json.loads(AESGCM(key).decrypt(base64.b64decode(doc["nonce"]), base64.b64decode(data), aad))
    except InvalidTag as e:
        raise BackupError("Wrong passphrase, or the file was changed") from e
    except (KeyError, ValueError, TypeError) as e:
        raise BackupError("The export file is damaged") from e
    for k in ("integrations", "settings", "preferences", "notification_targets"):
        if not isinstance(payload.get(k), (list if k in ("integrations", "notification_targets") else dict)):
            raise BackupError("The export file is damaged")
    return doc, payload


def _kv_label(key: str) -> str:
    if key in KV_LABELS:
        return KV_LABELS[key]
    if key.startswith("trash:sel:"):
        return "TRaSH choices"
    if key.startswith("trash:state:"):
        return "TRaSH managed items"
    return key


def _show(v: Any) -> Any:
    return v if isinstance(v, (str, int, float, bool)) or v is None else "(changed)"


def plan(db: Session, user_id: int, payload: dict) -> dict[str, Any]:
    """What an import would change, in words. Credential values are never shown."""
    cur = collect(db, user_id)
    names = {i["id"]: f"{i['name']}" for i in cur["integrations"] + payload["integrations"]}
    out: dict[str, Any] = {"integrations": {"added": [], "removed": [], "changed": [], "unchanged": 0},
                           "settings": [], "preferences": [], "notification_targets": {"added": [], "removed": [], "changed": [], "unchanged": 0}}
    old = {i["id"]: i for i in cur["integrations"]}
    new = {i["id"]: i for i in payload["integrations"]}
    for iid, n in new.items():
        o = old.get(iid)
        if o and o["type"] != n["type"]:  # same slot, different app: a removal plus an addition
            out["integrations"]["removed"].append({"name": o["name"], "type": o["type"], "address": f"{o['host']}:{o['port']}"})
            o = None
        if not o:
            out["integrations"]["added"].append({"name": n["name"], "type": n["type"], "address": f"{n['host']}:{n['port']}"})
            continue
        diff = [{"field": k, "from": _show(o.get(k)), "to": _show(n.get(k))} for k in INTEGRATION_FIELDS if o.get(k) != n.get(k)]
        if o["credentials"] != n.get("credentials"):
            diff.append({"field": "credentials", "from": "(set)", "to": "(replaced)"})
        if diff:
            out["integrations"]["changed"].append({"name": n["name"], "type": n["type"], "changes": diff})
        else:
            out["integrations"]["unchanged"] += 1
    for iid, o in old.items():
        if iid not in new:
            out["integrations"]["removed"].append({"name": o["name"], "type": o["type"], "address": f"{o['host']}:{o['port']}"})
    for key in sorted(set(cur["settings"]) | set(payload["settings"])):
        a, b = cur["settings"].get(key), payload["settings"].get(key)
        if a != b:
            iid = key.rsplit(":", 1)[-1]
            who = names.get(int(iid)) if iid.isdigit() else None
            out["settings"].append({"field": _kv_label(key) + (f" ({who})" if who else ""),
                                    "change": "added" if a is None else "removed" if b is None else "changed"})
    for key in sorted(set(cur["preferences"]) | set(payload["preferences"])):
        if cur["preferences"].get(key) != payload["preferences"].get(key):
            out["preferences"].append(key.replace("_", " "))
    ot = {t["name"]: t for t in cur["notification_targets"]}
    nt = {t["name"]: t for t in payload["notification_targets"]}
    for n, t in nt.items():
        if n not in ot:
            out["notification_targets"]["added"].append({"name": n, "summary": t.get("summary")})
        elif ot[n] != t:
            out["notification_targets"]["changed"].append({"name": n})
        else:
            out["notification_targets"]["unchanged"] += 1
    out["notification_targets"]["removed"] = [{"name": n} for n in ot if n not in nt]
    ig, tg = out["integrations"], out["notification_targets"]
    out["total"] = (len(ig["added"]) + len(ig["removed"]) + len(ig["changed"]) + len(out["settings"]) + len(out["preferences"])
                    + len(tg["added"]) + len(tg["removed"]) + len(tg["changed"]))
    return out


def apply(db: Session, user_id: int, payload: dict) -> list[int]:
    """Replace the configuration with the export's. Returns integration ids that were removed."""
    old_ids = {r.id for r in db.query(Integration).all()}
    new_ids = set()
    for i in payload["integrations"]:
        if i.get("type") is None or not isinstance(i.get("id"), int):
            raise BackupError("The export file is damaged")
        row = db.get(Integration, i["id"]) or Integration(id=i["id"])
        for k in INTEGRATION_FIELDS:
            if k in i:
                setattr(row, k, i[k])
        row.credentials = encrypt_json(i.get("credentials") or {})
        db.add(row)
        new_ids.add(i["id"])
    removed = sorted(old_ids - new_ids)
    for iid in removed:
        db.delete(db.get(Integration, iid))
    for row in db.query(KeyValue).all():
        if row.key.startswith(SKIP_KV_PREFIX) or (row.key.startswith("user:") and not row.key.startswith(f"user:{user_id}:")):
            continue
        db.delete(row)
    db.flush()
    db.query(ListItem).delete()
    for k, v in payload["settings"].items():
        if k == LIST_MEMORY:
            db.add_all([ListItem(**{f: x.get(f) for f in LIST_FIELDS}) for x in v])
            continue
        if k == CATALOG_KEYS:
            v = {"enc": encrypt_json(v)}
        if not k.startswith("user:") and not k.startswith(SKIP_KV_PREFIX):
            db.add(KeyValue(key=k, value=v))
    for k, v in payload["preferences"].items():
        db.add(KeyValue(key=f"user:{user_id}:{k}", value=v))
    db.query(NotificationTarget).delete()
    for t in payload["notification_targets"]:
        db.add(NotificationTarget(**{k: t.get(k) for k in TARGET_FIELDS if k in t}, secret=encrypt_json(t.get("secret") or {})))
    db.commit()
    return removed
