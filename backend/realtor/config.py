from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://realtor:realtor@db:5432/realtor"
    ors_api_key: str = ""
    ors_base_url: str = "https://api.openrouteservice.org"
    app_base_url: str = "http://localhost:8095"
    ntfy_server: str = "https://ntfy.sh"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    listing_request_delay_seconds: float = 3.0
    worker_poll_seconds: int = 30
    # Login (see USAGE.md). Off by default; turn on before exposing the app.
    auth_enabled: bool = False
    auth_dir: str = "/data/auth"


@lru_cache
def get_settings() -> Settings:
    return Settings()
