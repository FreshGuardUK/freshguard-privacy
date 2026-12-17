"""Application configuration.

Settings come from environment variables prefixed ``WMI_`` or a ``.env`` file in
the project root. Secrets (AI API keys, SMTP passwords) are *not* configured here;
they live in the OS credential store via :mod:`wmi.secrets`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WMI_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Server -------------------------------------------------------------
    host: str = Field("127.0.0.1", description="Bind address. Keep 127.0.0.1 unless you know why.")
    port: int = 8765

    # --- Storage ------------------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"
    database_url: str | None = Field(
        None, description="SQLAlchemy URL. Defaults to SQLite in data_dir."
    )

    # --- Collection ---------------------------------------------------------
    user_agent: str = "WildMotoIntelligence/0.1 (manufacturer content monitor)"
    request_timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_backoff_base_seconds: float = 2.0
    default_min_interval_seconds: float = 3.0  # politeness delay per host
    max_response_bytes: int = 8 * 1024 * 1024
    max_redirects: int = 5
    robots_cache_ttl_seconds: int = 12 * 3600
    allow_private_hosts: bool = Field(
        False, description="Test-only: permit localhost/private IPs (fixture servers)."
    )

    # --- Scheduler ----------------------------------------------------------
    scheduler_enabled: bool = True
    scheduler_dispatch_minutes: int = 5
    scan_workers: int = 2

    # --- Detection ----------------------------------------------------------
    missing_scans_before_discontinued: int = 2
    failures_before_error: int = 2  # consecutive failed scans before a source shows "Error"

    # --- Backups ------------------------------------------------------------
    auto_backup_enabled: bool = True
    auto_backup_keep: int = 14  # automatic backups kept; manual backups are never pruned
    min_text_change_chars: int = 40

    # --- Frontend -----------------------------------------------------------
    frontend_dist: Path = PROJECT_ROOT / "frontend" / "dist"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'wmi.db').as_posix()}"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.backups_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
