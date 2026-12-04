"""Lingarr → Settings: Integrations, Translation services, Translation behaviour, Automation and Subtitle validation.

Lingarr keeps every setting as a string under a key (POST /api/Setting/multiple/get reads a set of keys,
POST /api/Setting/multiple writes them). Only keys the running Lingarr returns are shown, so settings from
newer or older versions simply appear or disappear.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .app_settings import AppSettingsMixin, F, form, opts, section
from .base import ConnectorError

SERVICES = opts(("libretranslate", "LibreTranslate"), ("openai", "OpenAI"), ("anthropic", "Anthropic"), ("localai", "Local AI (OpenAI-compatible)"),
                ("gemini", "Google Gemini"), ("deepseek", "DeepSeek"), ("deepl", "DeepL"), ("google", "Google Translate"), ("bing", "Bing"),
                ("microsoft", "Microsoft"), ("yandex", "Yandex"))
B, I, T = "bool", "int", "text"

FORMS: dict[str, dict[str, Any]] = {
    "integrations": {"groups": [
        ("Radarr", [F("radarr_url", T, "Address", help="For example http://radarr:7878."), F("radarr_api_key", T, "API key", secret=True)]),
        ("Sonarr", [F("sonarr_url", T, "Address", help="For example http://sonarr:8989."), F("sonarr_api_key", T, "API key", secret=True)]),
    ]},
    "services": {"groups": [
        ("Service", [F("service_type", T, "Translation service", options=SERVICES),
                     F("source_languages", "multi", "Source languages", help="Subtitles in these languages are translated."),
                     F("target_languages", "multi", "Target languages", help="Languages subtitles are translated into.")]),
        ("LibreTranslate", [F("libretranslate_url", T, "Address"), F("libretranslate_api_key", T, "API key", secret=True)]),
        ("OpenAI", [F("openai_model", T, "Model"), F("openai_api_key", T, "API key", secret=True)]),
        ("Anthropic", [F("anthropic_model", T, "Model"), F("anthropic_api_key", T, "API key", secret=True), F("anthropic_version", T, "API version")]),
        ("Local AI", [F("local_ai_endpoint", T, "Endpoint"), F("local_ai_model", T, "Model"), F("local_ai_api_key", T, "API key", secret=True)]),
        ("Gemini", [F("gemini_model", T, "Model"), F("gemini_api_key", T, "API key", secret=True)]),
        ("DeepSeek", [F("deepseek_model", T, "Model"), F("deepseek_api_key", T, "API key", secret=True)]),
        ("DeepL", [F("deepl_api_key", T, "API key", secret=True)]),
    ]},
    "translation": {"groups": [
        ("AI prompt", [F("ai_prompt", "long", "Prompt"), F("ai_context_prompt_enabled", B, "Send surrounding lines as context"),
                       F("ai_context_prompt", "long", "Context prompt"), F("ai_context_before", I, "Lines of context before"),
                       F("ai_context_after", I, "Lines of context after"), F("custom_ai_parameters", "long", "Custom AI parameters", help="JSON, sent with every request.")]),
        ("Batches and retries", [F("use_batch_translation", B, "Translate in batches"), F("max_batch_size", I, "Maximum batch size", unit="lines"),
                                 F("request_timeout", I, "Request timeout", unit="minutes"), F("max_retries", I, "Maximum retries"),
                                 F("retry_delay", I, "Retry delay", unit="seconds"), F("retry_delay_multiplier", I, "Retry delay multiplier")]),
        ("Subtitle output", [F("fix_overlapping_subtitles", B, "Fix overlapping subtitles"), F("strip_subtitle_formatting", B, "Strip subtitle formatting"),
                             F("add_translator_info", B, "Add translator info to the subtitle"), F("ignore_captions", T, "Ignore captions",
                                                                                                   help="Comma-separated patterns, e.g. [Music]."),
                             F("remove_language_tag", B, "Remove the language tag from file names"), F("use_subtitle_tagging", B, "Tag translated subtitles"),
                             F("subtitle_tag", T, "Subtitle tag")]),
    ]},
    "automation": {"groups": [
        ("Automated translation", [F("automation_enabled", B, "Translate new subtitles automatically"),
                                   F("translation_schedule", T, "Translation schedule (cron)"), F("max_translations_per_run", I, "Maximum translations per run"),
                                   F("translation_cycle", T, "Translation cycle")]),
        ("Library sync", [F("movie_schedule", T, "Movie sync schedule (cron)"), F("show_schedule", T, "Show sync schedule (cron)"),
                          F("movie_age_threshold", I, "Only movies older than", unit="hours"), F("show_age_threshold", I, "Only shows older than", unit="hours")]),
    ]},
    "validation": {"groups": [
        ("Subtitle validation", [F("subtitle_validation_enabled", B, "Validate subtitles before translating"),
                                 F("subtitle_validation_maxfilesizebytes", I, "Maximum file size", unit="bytes"),
                                 F("subtitle_validation_maxsubtitlelength", I, "Maximum subtitle length", unit="characters"),
                                 F("subtitle_validation_minsubtitlelength", I, "Minimum subtitle length", unit="characters"),
                                 F("subtitle_validation_mindurationms", I, "Minimum duration", unit="ms"),
                                 F("subtitle_validation_maxdurationsecs", I, "Maximum duration", unit="seconds")]),
    ]},
}
SECTIONS = [
    section("services", "Translation services", "Settings", form("services", "Translation services", "Which service translates, its credentials, and the languages involved.")),
    section("translation", "Translation", "Settings", form("translation", "Translation", "Prompts, batching, retries and how translated subtitles are written.")),
    section("automation", "Automation", "Settings", form("automation", "Automation", "Automatic translation and how often Lingarr syncs with Radarr and Sonarr.")),
    section("integrations", "Integrations", "Settings", form("integrations", "Integrations", "How Lingarr reaches Radarr and Sonarr to find your media.")),
    section("validation", "Validation", "Settings", form("validation", "Subtitle validation", "Skip subtitles that look broken before spending translations on them.")),
]
LANG_KEYS = {"source_languages", "target_languages"}


class LingarrSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS

    def _keys(self, area: str) -> list[str]:
        return [e["key"] for _, es in self.SETTINGS_FORMS[area]["groups"] for e in es]

    async def _form_load(self, area: str) -> dict[str, Any]:
        self._form(area)
        raw = await self.request("POST", "/api/Setting/multiple/get", json=self._keys(area))  # type: ignore[attr-defined]
        if not isinstance(raw, dict):
            raise ConnectorError("bad_response", "Lingarr didn't return its settings")
        types = {e["key"]: e["type"] for _, es in self.SETTINGS_FORMS[area]["groups"] for e in es}
        out: dict[str, Any] = {}
        self._lang_names: dict[str, str] = {}
        for k, v in raw.items():
            t = types.get(k)
            if t is None:
                continue
            s = "" if v is None else str(v)
            if k in LANG_KEYS:
                try:
                    items = json.loads(s) if s else []
                except ValueError:
                    items = []
                codes = []
                for x in items if isinstance(items, list) else []:
                    if isinstance(x, dict) and x.get("code"):
                        codes.append(x["code"])
                        self._lang_names[x["code"]] = x.get("name") or x["code"]
                out[k] = codes
            elif t == B:
                out[k] = s.lower() == "true"
            elif t == I:
                try:
                    out[k] = int(s or 0)
                except ValueError:
                    out[k] = s  # keep odd values visible as text
            else:
                out[k] = s
        return out

    def _build(self, spec: dict[str, Any], key: str, value: Any, group: str | None, dyn: dict[str, list[dict]]) -> dict[str, Any] | None:
        if spec.get("type") == I and not isinstance(value, int):
            spec = {**spec, "type": T}
        return super()._build(spec, key, value, group, dyn)

    async def _form_options(self, area: str, data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        if area != "services":
            return {}
        r = await self.soft(langs=self.get("/api/Translate/languages"))  # type: ignore[attr-defined]
        langs = [{"value": x.get("code"), "label": x.get("name") or x.get("code")} for x in r["langs"] or [] if isinstance(x, dict) and x.get("code")]
        known = {o["value"] for o in langs}
        extra = [{"value": c, "label": n} for c, n in getattr(self, "_lang_names", {}).items() if c not in known]
        opts_ = sorted([*langs, *extra], key=lambda o: str(o["label"]).lower())
        return {k: opts_ for k in LANG_KEYS if k in data}

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        out: dict[str, str] = {}
        for k, v in changes.items():
            if k in LANG_KEYS:
                names = {o["value"]: o["label"] for o in fields[k].get("options") or []}
                out[k] = json.dumps([{"name": names.get(c, c), "code": c} for c in v])
            elif isinstance(v, bool):
                out[k] = "true" if v else "false"
            else:
                out[k] = "" if v is None else str(v)
            if k == "custom_ai_parameters" and out[k].strip():
                try:
                    json.loads(out[k])
                except ValueError as e:
                    raise ConnectorError("config", "Custom AI parameters must be valid JSON") from e
            if re.search(r"_schedule$", k) and out[k] and len(out[k].split()) not in (5, 6):
                raise ConnectorError("config", f"{fields[k]['label']} isn't a valid cron schedule")
        await self.request("POST", "/api/Setting/multiple", json=out, expect_json=False)  # type: ignore[attr-defined]
