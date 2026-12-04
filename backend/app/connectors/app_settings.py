"""Settings editing for the apps that aren't Servarr apps: qBittorrent, SABnzbd, Bazarr, Jellyfin, Plex, Seerr and Lingarr.

It follows the same rules as the Sonarr/Radarr/Prowlarr editor (arr_settings.py) and answers on the same
endpoints, so the UI is shared:

* every write starts from a fresh read of the app's settings and sends only what the user changed;
* secrets (passwords, API keys, tokens) never reach the browser: a placeholder stands in for them;
* settings ArrHub's own connection depends on are flagged ("risky"), and credentials ArrHub logs in with
  are not editable at all;
* only keys the app itself returned can be written, with the same type they already have.

A connector declares its menu (SETTINGS_SECTIONS), its forms (SETTINGS_FORMS) and its lists
(SETTINGS_LISTS), and implements the small load/store hooks for its API.
"""
from __future__ import annotations

import re
from typing import Any, Callable, ClassVar

from .arr_settings import SECRET, humanize
from .base import ConnectorError

TEXT_MAX = 4000
LONG_MAX = 50_000
LIST_MAX = 1000


def F(key: str, type_: str = "auto", label: str | None = None, **kw: Any) -> dict[str, Any]:
    """A field in a form or list. type 'auto' takes the type of the app's current value."""
    return {"key": key, "type": type_, **({"label": label} if label else {}), **kw}


def opts(*pairs: tuple[Any, str]) -> list[dict[str, Any]]:
    return [{"value": v, "label": lab} for v, lab in pairs]


def label_of(key: str) -> str:
    last = key.rsplit(".", 1)[-1]
    if "_" in last or last.islower():
        words = last.replace("_", " ").split()
        return " ".join([words[0].capitalize(), *words[1:]]) if words else last
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", last)
    words = s.split()
    return " ".join([words[0][0].upper() + words[0][1:], *[w if w.isupper() and len(w) > 1 else w.lower() for w in words[1:]]]) if words else humanize(last)


def flatten(d: dict[str, Any], prefix: str = "", depth: int = 3) -> dict[str, Any]:
    """{'a': {'b': 1}} -> {'a.b': 1}. Lists and scalars stay values; deeper objects are left out."""
    out: dict[str, Any] = {}
    for k, v in (d or {}).items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            if depth > 1:
                out.update(flatten(v, f"{key}.", depth - 1))
        else:
            out[key] = v
    return out


def unflatten_into(doc: dict[str, Any], key: str, value: Any) -> None:
    parts = key.split(".")
    cur = doc
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = cur[p] = {}
        cur = nxt
    cur[parts[-1]] = value


def _auto_type(v: Any) -> str | None:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str) or v is None:
        return "text"
    if isinstance(v, list) and all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in v):
        return "list"
    return None


def _bad(f: dict) -> ConnectorError:
    return ConnectorError("config", f"Invalid value for {f['label']}")


def check_value(f: dict[str, Any], cur: Any, v: Any) -> Any:
    """Validate a new value for field f (already built, with type and options). Returns the cleaned value."""
    t = f["type"]
    if t == "bool":
        if not isinstance(v, bool):
            raise _bad(f)
        return v
    if t == "int":
        if not isinstance(v, int) or isinstance(v, bool):
            raise _bad(f)
        if "min" in f and v < f["min"] or "max" in f and v > f["max"]:
            raise ConnectorError("config", f"{f['label']} must be between {f.get('min', '…')} and {f.get('max', '…')}")
        return v
    if t == "float":
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise _bad(f)
        return float(v)
    if t == "select":
        allowed = [o["value"] for o in f.get("options") or []]
        if v != cur and v not in allowed:
            raise ConnectorError("config", f"Invalid choice for {f['label']}")
        return v
    if t == "multi":
        allowed = [o["value"] for o in f.get("options") or []]
        if not isinstance(v, list) or any(x not in allowed and x not in (cur or []) for x in v):
            raise ConnectorError("config", f"Invalid choice for {f['label']}")
        return list(dict.fromkeys(v))
    if t == "flags":
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise _bad(f)
        known = 0
        for o in f.get("options") or []:
            known |= int(o["value"])
        if v & ~(known | int(cur or 0)):
            raise ConnectorError("config", f"Invalid choice for {f['label']}")
        return v
    if t == "list":
        if not isinstance(v, list) or len(v) > LIST_MAX or not all(isinstance(x, str) and len(x) <= TEXT_MAX for x in v):
            raise _bad(f)
        return [x.strip() for x in v if x.strip()]
    if t == "secret":
        if not isinstance(v, str) or len(v) > TEXT_MAX:
            raise _bad(f)
        return v
    # text, long, format, path
    if v is None:
        v = ""
    if not isinstance(v, str) or len(v) > (LONG_MAX if t == "long" else TEXT_MAX):
        raise _bad(f)
    return v.strip() if t == "path" else v


def _same(a: Any, b: Any) -> bool:
    return (a if a is not None else "") == (b if b is not None else "")


class AppSettingsMixin:
    """Generic forms and lists over an app's own settings API. Mixed into a BaseConnector subclass."""
    # The settings menu: [{"id", "label", "group", "blocks": [{"t": "config", "area", "title", "intro", "restart"?} |
    #                                                          {"t": "resource", "res", "title", "intro"}]}]
    SETTINGS_SECTIONS: ClassVar[list[dict[str, Any]]] = []
    # area -> {"groups": [(group, [key | F(...)]), …], "auto": group for any other key or None, "hide": regex,
    #          "auto_match"/"auto_skip": regexes for auto keys, "auto_by_prefix": group auto keys by "prefix." with "prefix_labels"}
    SETTINGS_FORMS: ClassVar[dict[str, dict[str, Any]]] = {}
    # res -> {"one", "fields": [F(...)], "defaults", "title": fn(row), "subtitle": fn(row), "protected": fn(row),
    #         "can_create", "can_edit", "can_delete", "required": [keys]}
    SETTINGS_LISTS: ClassVar[dict[str, dict[str, Any]]] = {}
    # keys whose values are secrets (matched on the last part of the key)
    SECRET_KEYS: ClassVar[re.Pattern[str]] = re.compile(r"(password|passwd|api_?key|apikey|token|secret|pwd)$", re.I)
    # keys never shown or written (ArrHub's own credentials, internal ids)
    HIDDEN_KEYS: ClassVar[re.Pattern[str]] = re.compile(r"^$")
    RESTARTABLE: ClassVar[bool] = False

    # ---- hooks -----------------------------------------------------------------------------------
    async def _form_load(self, area: str) -> dict[str, Any]:
        raise NotImplementedError

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        raise NotImplementedError

    async def _form_options(self, area: str, data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        """Choices that come from the app itself (profiles, languages…), keyed by field key."""
        return {}

    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def _list_create(self, res: str, values: dict[str, Any]) -> Any:
        raise NotImplementedError

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        raise NotImplementedError

    async def _list_delete(self, res: str, rid: str, row: dict[str, Any]) -> None:
        raise NotImplementedError

    async def _list_options(self, res: str, rows: list[dict[str, Any]]) -> tuple[dict[str, list[dict]], dict[str, dict[str, list[dict]]]]:
        """(options for every item, per-item options by id)."""
        return {}, {}

    async def _restart(self) -> None:
        raise ConnectorError("config", f"{self.meta.name} can't be restarted from ArrHub")  # type: ignore[attr-defined]

    # ---- forms -----------------------------------------------------------------------------------
    def _form(self, area: str) -> dict[str, Any]:
        if area not in self.SETTINGS_FORMS:
            raise ConnectorError("config", f"Unknown settings area '{area}'")
        return self.SETTINGS_FORMS[area]

    def _hidden(self, key: str, form: dict[str, Any]) -> bool:
        h = form.get("hide")
        return bool(self.HIDDEN_KEYS.search(key) or (h and re.search(h, key)))

    def _build(self, spec: dict[str, Any], key: str, value: Any, group: str | None, dyn: dict[str, list[dict]]) -> dict[str, Any] | None:
        t = spec.get("type", "auto")
        if t == "auto":
            t = _auto_type(value)
            if t is None:
                return None
        f: dict[str, Any] = {k: v for k, v in spec.items() if k not in ("type", "options_fn")}
        f["key"], f["type"], f["value"] = key, t, value
        f.setdefault("label", label_of(key))
        if key in dyn:
            f["options"] = dyn[key]
            if t not in ("multi", "flags"):
                f["type"] = "select"
        if callable(spec.get("options_fn")):
            f["options"] = spec["options_fn"](value)
        if f.get("options") is not None and f["type"] not in ("multi", "flags"):
            f["type"] = "select"
        if f["type"] == "select" and f.get("options") is not None and value not in [o["value"] for o in f["options"]]:
            f["options"] = [*f["options"], {"value": value, "label": "(not set)" if value in (None, "") else str(value)}]
        if f["type"] in ("text", "auto") and spec.get("secret") is not False and self.SECRET_KEYS.search(key.rsplit(".", 1)[-1]) or spec.get("secret"):
            f["type"], f["value"] = "secret", SECRET if value not in (None, "") else ""
        if group:
            f["group"] = group
        return f

    def _fields(self, area: str, data: dict[str, Any], dyn: dict[str, list[dict]]) -> list[dict[str, Any]]:
        form = self._form(area)
        fields: list[dict[str, Any]] = []
        placed: set[str] = set()
        for group, entries in form.get("groups", []):
            for e in entries:
                spec = F(e) if isinstance(e, str) else e
                k = spec["key"]
                if k not in data or self._hidden(k, form) or k in placed:
                    continue
                f = self._build(spec, k, data[k], group or None, dyn)
                if f:
                    fields.append(f)
                placed.add(k)
        auto = form.get("auto")
        if auto:
            for k in sorted(data):
                if k in placed or self._hidden(k, form) or not re.search(form.get("auto_match", ""), k):
                    continue
                if form.get("auto_skip") and re.search(form["auto_skip"], k):
                    continue
                group = auto if isinstance(auto, str) else None
                if form.get("auto_by_prefix") and "." in k:
                    prefix = k.split(".", 1)[0]
                    group = form.get("prefix_labels", {}).get(prefix, label_of(prefix))
                f = self._build(F(k), k, data[k], group, dyn)
                if f:
                    fields.append(f)
        return fields

    async def settings_config(self, area: str) -> dict[str, Any]:
        self._form(area)
        data = await self._form_load(area)
        dyn = await self._form_options(area, data)
        return {"area": area, "fields": self._fields(area, data, dyn)}

    async def settings_config_save(self, area: str, changes: dict[str, Any]) -> dict[str, Any]:
        self._form(area)
        if not changes:
            raise ConnectorError("config", "Nothing to change")
        data = await self._form_load(area)
        dyn = await self._form_options(area, data)
        fields = {f["key"]: f for f in self._fields(area, data, dyn)}
        diff, out = [], {}
        for k, v in changes.items():
            f = fields.get(k)
            if f is None:
                raise ConnectorError("config", f"Unknown setting '{k}'")
            if f["type"] == "secret":
                if v == SECRET:
                    continue
                nv = check_value(f, None, v)
                if nv != (data.get(k) or ""):
                    diff.append({"field": f["label"], "from": "(set)" if data.get(k) else None, "to": "(changed)" if nv else None, "secret": True})
                    out[k] = nv
                continue
            nv = check_value(f, data.get(k), v)
            if not _same(nv, data.get(k)):
                d = {"field": f["label"], "from": data.get(k), "to": nv}
                if f.get("restart"):
                    d["restart"] = True
                diff.append(d)
                out[k] = nv
        if out:
            await self._form_store(area, out, data, fields)
        return {"changed": diff, "restart": any(d.get("restart") for d in diff)}

    async def settings_restart(self) -> dict[str, Any]:
        await self._restart()
        return {"restarting": True}

    # ---- lists -----------------------------------------------------------------------------------
    def _list(self, res: str) -> dict[str, Any]:
        if res not in self.SETTINGS_LISTS:
            raise ConnectorError("config", f"Unknown settings list '{res}'")
        return self.SETTINGS_LISTS[res]

    def _list_fields(self, spec: dict[str, Any], common: dict[str, list[dict]]) -> list[dict[str, Any]]:
        out = []
        for f in spec["fields"]:
            g = {k: v for k, v in f.items()}
            g.setdefault("label", label_of(f["key"]))
            if f["key"] in common:
                g["options"] = common[f["key"]]
                if g["type"] not in ("multi", "flags"):
                    g["type"] = "select"
            out.append(g)
        return out

    async def settings_resources(self, res: str) -> dict[str, Any]:
        spec = self._list(res)
        rows = await self._list_load(res)
        common, per_item = await self._list_options(res, rows)
        fields = self._list_fields(spec, common)
        items = []
        for r in rows:
            values = {}
            for f in fields:
                if f["key"] not in r:
                    continue
                v = r[f["key"]]
                values[f["key"]] = (SECRET if v not in (None, "") else "") if f["type"] == "secret" else v
            prot = spec.get("protected")
            use = spec.get("in_use")
            it = {"id": r["id"], "title": spec["title"](r), "subtitle": spec["subtitle"](r) if spec.get("subtitle") else "",
                  "values": values, "protected": bool(prot and prot(r)), "in_use": bool(use and use(r))}
            if str(r["id"]) in per_item:
                it["options"] = per_item[str(r["id"])]
            items.append(it)
        return {"res": res, "one": spec["one"], "fields": fields, "items": items, "defaults": spec.get("defaults", {}), "tags": [],
                "can_create": spec.get("can_create", True), "can_edit": spec.get("can_edit", True), "can_delete": spec.get("can_delete", True)}

    def _check_list_values(self, fields: list[dict], values: dict[str, Any], row: dict[str, Any] | None,
                           item_opts: dict[str, list[dict]]) -> tuple[dict[str, Any], list[dict]]:
        by = {f["key"]: f for f in fields}
        out, diff = {}, []
        for k, v in values.items():
            f = by.get(k)
            if f is None:
                raise ConnectorError("config", f"Unknown setting '{k}'")
            if k in item_opts:
                f = {**f, "options": item_opts[k], "type": "select" if f["type"] not in ("multi", "flags") else f["type"]}
            old = row.get(k) if row else None
            if f["type"] == "secret":
                if v == SECRET or (row is None and v in ("", None)):
                    continue
                nv = check_value(f, None, v)
                if row is None or nv != (old or ""):
                    diff.append({"field": f["label"], "from": "(set)" if old else None, "to": "(changed)" if nv else None, "secret": True})
                    out[k] = nv
                continue
            if row is not None and f.get("fixed") and not _same(v, old):
                raise ConnectorError("config", f"{f['label']} can't be changed once it's created")
            nv = check_value(f, old, v)
            if row is None or not _same(nv, old):
                diff.append({"field": f["label"], "from": old, "to": nv})
                out[k] = nv
        return out, diff

    async def settings_resource_save(self, res: str, rid: str | None, values: dict[str, Any]) -> dict[str, Any]:
        spec = self._list(res)
        rows = await self._list_load(res)
        common, per_item = await self._list_options(res, rows)
        fields = self._list_fields(spec, common)
        if rid is None:
            if not spec.get("can_create", True):
                raise ConnectorError("config", f"New {spec['one']}s can't be added from ArrHub")
            out, diff = self._check_list_values(fields, values, None, {})
            full = {**spec.get("defaults", {}), **out}
            for k in spec.get("required", []):
                if full.get(k) in (None, "", []):
                    raise ConnectorError("config", f"{next((f['label'] for f in fields if f['key'] == k), k)} is required")
            new_id = await self._list_create(res, full)
            return {"changed": diff, "id": new_id, "created": True}
        row = next((r for r in rows if str(r["id"]) == str(rid)), None)
        if row is None:
            raise ConnectorError("not_found", f"That {spec['one']} no longer exists in {self.meta.name}")  # type: ignore[attr-defined]
        if not spec.get("can_edit", True):
            raise ConnectorError("config", f"{spec['one'].capitalize()}s can't be edited from ArrHub")
        out, diff = self._check_list_values(fields, values, row, per_item.get(str(rid), {}))
        for k in spec.get("required", []):
            if k in out and out[k] in (None, "", []):
                raise ConnectorError("config", f"{next((f['label'] for f in fields if f['key'] == k), k)} is required")
        if out:
            await self._list_update(res, str(rid), row, out)
        return {"changed": diff, "id": rid}

    async def settings_resource_delete(self, res: str, rid: str) -> dict[str, Any]:
        spec = self._list(res)
        if not spec.get("can_delete", True):
            raise ConnectorError("config", f"{spec['one'].capitalize()}s can't be removed from ArrHub")
        rows = await self._list_load(res)
        row = next((r for r in rows if str(r["id"]) == str(rid)), None)
        if row is None:
            raise ConnectorError("not_found", f"That {spec['one']} no longer exists in {self.meta.name}")  # type: ignore[attr-defined]
        prot = spec.get("protected")
        if prot and prot(row):
            raise ConnectorError("config", f"This {spec['one']} can't be removed")
        use = spec.get("in_use")
        if use and use(row):
            raise ConnectorError("config", f"This {spec['one']} is still in use")
        await self._list_delete(res, str(rid), row)
        return {"name": spec["title"](row)}


def section(id_: str, label: str, group: str, *blocks: dict[str, Any]) -> dict[str, Any]:
    return {"id": id_, "label": label, "group": group, "blocks": list(blocks)}


def form(area: str, title: str, intro: str, restart: bool = False) -> dict[str, Any]:
    return {"t": "config", "area": area, "title": title, "intro": intro, **({"restart": True} if restart else {})}


def lst(res: str, title: str, intro: str = "") -> dict[str, Any]:
    return {"t": "resource", "res": res, "title": title, "intro": intro}


Pred = Callable[[dict[str, Any]], Any]
