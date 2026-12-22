"""Bootstrap configuration. Only infrastructure settings live here; everything else
is configured from the UI and stored in SQLite."""
from __future__ import annotations

import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger("arrhub.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ARRHUB_", env_file=None, extra="ignore")

    config_dir: Path = Path("/config")
    secret_key: str = ""  # used to derive the credential encryption key
    session_ttl_hours: int = 24 * 14
    cookie_secure: bool = False  # set true when served over HTTPS (reverse proxy)
    log_level: str = "INFO"
    static_dir: Path = Path(__file__).resolve().parent.parent / "static"
    tz: str = os.environ.get("TZ", "Asia/Amman")
    # Seerr only knows TMDB poster paths; ArrHub fetches them server-side (browsers never contact TMDB).
    tmdb_image_base: str = "https://image.tmdb.org"
    # Discover and lists (D42): only contacted once the owner adds a TMDB or Trakt key.
    tmdb_api: str = "https://api.themoviedb.org/3"
    trakt_api: str = "https://api.trakt.tv"
    tvdb_image_base: str = "https://artworks.thetvdb.com"
    # Built-in TRaSH engine (D32): the only non-LAN traffic besides TMDB posters. Only the guide's
    # JSON files are fetched (GitHub tree listing + raw files); a mirror can be configured here.
    trash_repo: str = "TRaSH-Guides/Guides"
    trash_branch: str = "master"
    github_api: str = "https://api.github.com"
    github_raw: str = "https://raw.githubusercontent.com"

    @property
    def db_path(self) -> Path:
        return self.config_dir / "arrhub.db"

    def resolved_secret_key(self) -> str:
        """Return the encryption secret. Falls back to a generated key file in /config
        (with a loud warning) so first-run never fails, but env var is recommended."""
        if self.secret_key:
            return self.secret_key
        key_file = self.config_dir / ".secret_key"
        if key_file.exists():
            return key_file.read_text().strip()
        log.warning(
            "ARRHUB_SECRET_KEY is not set. Generated a key in %s. Set ARRHUB_SECRET_KEY "
            "in your .env so credentials are not encrypted with a key stored next to the DB.",
            key_file,
        )
        key = secrets.token_urlsafe(48)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        key_file.write_text(key)
        key_file.chmod(0o600)
        return key


@lru_cache
def get_settings() -> Settings:
    return Settings()
