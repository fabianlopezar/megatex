from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Megatex - Cartera y Recaudo"
    environment: str = "local"
    database_url: str = (
        "postgresql+psycopg://megatex:megatex_dev_password@localhost:5432/megatex"
    )
    db_echo: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
