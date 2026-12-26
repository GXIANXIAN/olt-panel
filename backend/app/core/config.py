from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from ``PANEL_*`` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="PANEL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "MA5608T 光链路监控"
    app_version: str = "0.3.0"
    environment: Literal["development", "production", "test"] = "development"

    data_dir: Path = Field(default=Path("data"))
    database_url: str | None = None

    # Data source: "mock" for local development, "snmp" in production.
    mode: Literal["mock", "snmp"] = "mock"
    olt_name: str = "MA5608T OLT"
    olt_host: str = "192.0.2.10"
    olt_snmp_port: int = 161
    snmp_community: str | None = None
    snmp_timeout_seconds: float = 2.0
    snmp_retries: int = 1
    poll_interval_seconds: int = 15
    polling_enabled: bool = True
    scheduler_enabled: bool = True
    # Controlled ONU writes (phase 3): enabled by user decision; admins can
    # pause/resume at runtime. Never send SET unless this master switch,
    # the pause switch, and a configured read-write community all allow it.
    onu_write_enabled: bool = True
    schedule_timezone: str = "Asia/Shanghai"
    stale_cycles: float = 3.0

    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    cookie_name: str = "olt_panel_session"
    cookie_secure: bool = False

    login_max_attempts: int = 5
    login_window_minutes: int = 5
    login_lock_minutes: int = 5

    @property
    def resolved_data_dir(self) -> Path:
        return self.data_dir.expanduser().resolve()

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = self.resolved_data_dir / "olt_panel.db"
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def secret_key_file(self) -> Path:
        return self.resolved_data_dir / "secret.key"

    @property
    def frontend_dist_dir(self) -> Path:
        # app/core/config.py -> backend/app/core/config.py; repository root is parents[3].
        return Path(__file__).resolve().parents[3] / "frontend" / "dist"

    @property
    def stale_after_seconds(self) -> float:
        return max(float(self.poll_interval_seconds) * self.stale_cycles, 30.0)

    def ensure_directories(self) -> None:
        for name in ("", "backups", "exports"):
            (self.resolved_data_dir / name).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
