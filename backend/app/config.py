from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings can be overridden with NEWSFEED_* environment variables or a .env file."""

    model_config = SettingsConfigDict(env_prefix="NEWSFEED_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    database_url: str | None = None

    seed_on_empty: bool = True
    scheduler_enabled: bool = True
    scheduler_tick_seconds: int = 60
    fetch_workers: int = 4
    default_refresh_minutes: int = 30
    max_image_lookups_per_fetch: int = 10

    # Directory containing the built frontend (index.html + assets/). Served at "/" when set.
    static_dir: Path | None = None

    user_agent: str = "Mozilla/5.0 (compatible; newsfeed/0.1; self-hosted feed reader)"

    # Login password (alternative to `python -m app set-password`; handy for Docker).
    password: str | None = None
    # Contact for web push (VAPID "sub" claim): a mailto: or https: URL you control.
    vapid_subject: str = "mailto:newsfeed@example.com"

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'newsfeed.db').as_posix()}"


settings = Settings()
